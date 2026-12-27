// V19. All times are integer UTC seconds. The wall clock controls presentation only.
const ok = (condition, message) => { if (!condition) throw Error(message); };
const integer = Number.isSafeInteger;
const dot = (a,b) => a.reduce((r,v,j) => r+v*b[j], 0);
const vector = (n) => Array(n).fill(0);
const standardize = (x, mean, scale) =>
    x.map((v,j) => Math.max(-3, Math.min(3, (v-mean[j])/scale[j])));

// Solve the positive-definite ridge normal equations by Cholesky decomposition.
function solve(a,b) {
    const n=b.length, l=Array.from({length:n},()=>vector(n));
    const y=vector(n), w=vector(n);
    for(let i=0;i<n;++i) {
        for(let j=0;j<=i;++j) {
            let v=a[i][j];
            for(let k=0;k<j;++k)v-=l[i][k]*l[j][k];
            l[i][j]=i===j ? Math.sqrt(v) : v/l[j][j];
        }
        y[i]=(b[i]-dot(l[i],y))/l[i][i];
    }
    for(let i=n-1;i>=0;--i) {
        let v=y[i];
        for(let j=i+1;j<n;++j)v-=l[j][i]*w[j];
        w[i]=v/l[i][i];
    }
    ok(w.every(Number.isFinite),'Invalid fit');
    return w;
}

export function score(model,x) {
    return model.bias + dot(model.weights, standardize(x,model.mean,model.scale));
}

export function fit(rows, at) {
    ok(rows.length>=60 && rows.every(r=>r.ready<at),'Unresolved or insufficient examples');
    const n=rows.length, d=rows[0].x.length;
    const mean=vector(d), scale=vector(d), center=vector(d);
    let response=0;
    for(const row of rows) {
        response+=row.y/n;
        for(let j=0;j<d;j++)mean[j]+=row.x[j]/n;
    }
    for(const row of rows)for(let j=0;j<d;j++)scale[j]+=(row.x[j]-mean[j])**2/n;
    for(let j=0;j<d;j++)scale[j]=scale[j]<=1e-28 ? 1 : Math.sqrt(scale[j]);
    const z=rows.map(r=>standardize(r.x,mean,scale));
    for(const x of z)for(let j=0;j<d;j++)center[j]+=x[j]/n;
    const a=Array.from({length:d},()=>vector(d)), b=vector(d);
    for(let j=0;j<d;j++)a[j][j]=50;
    for(let i=0;i<n;i++) {
        const x=z[i];
        for(let j=0;j<d;j++) {
            const v=x[j]-center[j];
            b[j]+=v*(rows[i].y-response);
            for(let k=0;k<=j;k++)a[j][k]+=v*(x[k]-center[k]);
        }
    }
    const weights=solve(a,b), bias=response-dot(weights,center);
    const sorted=z.map(x=>bias+dot(x,weights)).sort((a,b)=>a-b);
    const q=.75*(n-1), lo=Math.floor(q);
    const cutoff=sorted[lo]+(q-lo)*(sorted[lo+1]-sorted[lo]);
    return {at, trainedThrough:rows[n-1].ready, n,mean,scale,weights,bias,cutoff};
}

function validate(tape) {
    const {schema,start,live,end,step,capital,horizon,stop,names,signals,settlements}=tape;
    ok(schema==='qf-replay/1' && [start,live,end,step,capital,horizon,stop].every(integer)
      && start<live && live<end && step>=60 && step<=86400 && end-start<=366*86400
      && horizon>0 && stop>0 && capital>=100 && capital%100===0,'Invalid clock');
    ok(names.length>0 && names.length<=32 && signals.length<=10000 &&
       settlements.length===2*signals.length,'Invalid dimensions');
    let last=start;
    for(const [t,x,allowed] of signals) {
        ok(integer(t) && t>=last && t+horizon<end && typeof allowed==='boolean'
           && x.length===names.length && x.every(v=>Number.isFinite(v)&&Math.abs(v)<1e10),
           'Bad observation');
        last=t;
    }
    const seen=new Set();
    last=start;
    for(const [at,i,k,value,entered] of settlements) {
        ok(integer(i) && i>=0 && i<signals.length && (k===0||k===1) && integer(at)
           && at>=last && signals[i][0]<at && at<=signals[i][0]+horizon && !seen.has(i*2+k)
           && typeof entered==='boolean' && (value===null || (integer(value)&&value>=0))
           && (entered || value===capital/100),'Invalid settlement');
        last=at;
        seen.add(i*2+k);
    }
}

class Account {
    constructor(tape) {
        this.stake=tape.capital/100;
        this.limit=tape.stop*this.stake;
        this.initial=this.cash=tape.capital;
        this.closed=this.wins=this.blocked=this.realized=this.today=this.skips=this.cancelled=0;
        this.day=-1;
        this.pending=new Set();
        this.best=null;
        this.history=[[tape.live,0]];
    }
    roll(t) {
        const day=Math.floor(t/86400);
        if(this.day!==day){this.day=day;this.today=0;}
    }
    request(i,t) {
        this.roll(t);
        if(this.pending.size+this.blocked>=3 || this.cash<this.stake || this.today<=-this.limit) {
            this.skips++;
            return;
        }
        this.pending.add(i);
        this.cash-=this.stake;
    }
    settle([at,i,,value,entered]) {
        if(!this.pending.delete(i))return;
        this.roll(at);
        if(value===null)this.blocked++;
        else {
            this.cash+=value;
            if(!entered)this.cancelled++;
            else {
                const pnl=value-this.stake;
                this.closed++;
                this.wins+=Number(pnl>0);
                this.best=this.best===null ? pnl : Math.max(this.best,pnl);
                this.today+=pnl;
                this.realized+=pnl;
            }
        }
        ok(integer(this.cash)&&this.cash>=0&&this.cash===this.initial+this.realized-
           this.stake*(this.pending.size+this.blocked),'Cash mismatch');
        if(entered)this.history.push([at,this.net]);
    }
    get net() {return this.realized-this.blocked*this.stake;}
    summary(){
        return {closed:this.closed,wins:this.wins,blocked:this.blocked,pending:this.pending.size,
            skipped:this.skips,unfilled:this.cancelled,cash:this.cash,realized:this.realized,
            conservative:this.net,withoutBest:this.best===null?null:this.net-this.best};
    }
}

export class Replay {
    constructor(tape) {
        validate(tape);
        this.tape=tape;
        this.reset();
    }
    reset() {
        this.time=this.tape.start;
        this.signal=this.settled=this.matured=0;
        this.nextFit=this.tape.live;
        this.examples=[];
        this.training=[];
        this.answers=new Map();
        this.forecasts=[];
        this.model=this.fixed=null;
        this.books=[0,1].map(()=>({adaptive:new Account(this.tape),fixed:new Account(this.tape)}));
    }
    retrain(t) {
        if(this.examples.length<60 || this.examples.length===this.model?.n)return;
        this.model=fit(this.examples,t);
        this.fixed??=this.model;
        this.training.push({at:t,n:this.model.n,through:this.model.trainedThrough,
            cutoff:this.model.cutoff});
    }
    decision(i) {
        const [t,x,allowed]=this.tape.signals[i];
        if(!this.model)return;
        const adaptive=score(this.model,x), fixed=score(this.fixed,x);
        const take=allowed && adaptive>=this.model.cutoff;
        const control=allowed && fixed>=this.fixed.cutoff;
        this.forecasts.push({t,i,fit:this.model.at,adaptive,fixed,take,control});
        for(const book of this.books) {
            if(take)book.adaptive.request(i,t);
            if(control)book.fixed.request(i,t);
        }
    }
    settle(s) {
        const [,i,k,value,entered]=s;
        const book=this.books[k];
        book.fixed.settle(s);
        book.adaptive.settle(s);
        // All eligible migrations supply independent, hypothetical shadow observations.
        if(k===1)this.answers.set(i,{value,entered});
    }
    learn(i) {
        const {signals,horizon,capital}=this.tape;
        const {value,entered}=this.answers.get(i);
        this.answers.delete(i);
        if(!entered)return;
        const stake=capital/100, pnl=(value??0)-stake;
        const y=Math.min(1,pnl/stake)-.25*Number(5*pnl<=-stake);
        this.examples.push({ready:signals[i][0]+horizon,x:signals[i][1],y});
    }
    advance(to) {
        const {start,end,step,signals,settlements,horizon}=this.tape;
        ok(integer(to)&&to>=start&&to<=end,'Invalid seek');
        if(to<this.time)this.reset();
        for(;;) {
            const a=settlements[this.settled]?.[0]??Infinity;
            const b=(signals[this.matured]?.[0]??Infinity)+horizon+1;
            const c=this.nextFit<=end ? this.nextFit : Infinity;
            const d=signals[this.signal]?.[0]??Infinity;
            const tick=Math.min(a,b,c,d);
            if(tick>to)break;
            // Same-second order is independent of animation frames and playback speed.
            if(a===tick)this.settle(settlements[this.settled++]);
            else if(b===tick)this.learn(this.matured++);
            else if(c===tick){this.retrain(tick);this.nextFit+=step;}
            else this.decision(this.signal++);
        }
        this.time=to;
        return this;
    }
    export() {
        const {key,names,live,step,capital}=this.tape;
        return {protocol:'qf-auto/1',source:key,asOf:this.time,live,step,capital,
            execution:false,names,examples:this.examples.length,training:this.training.slice(),
            model:this.model,fixed:this.fixed,observations:this.signal,
            portfolios:this.books.map(b=>({adaptive:b.adaptive.summary(),fixed:b.fixed.summary()})),
            forecasts:this.forecasts.slice()};
    }
}
