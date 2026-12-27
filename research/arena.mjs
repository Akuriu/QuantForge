// V20. Only the matching same-time reference decision reaches a challenger.
import {Replay,score} from './playback.mjs';

export const methods = ['v19','crowd','familiar','exits','blend','guard','pilot'];
const dynamic = new Set(['exits','blend','guard']);
const augmented = new Set(['crowd','blend','guard']);

function normalize(x,model) {
    return x.map((v,j)=>Math.max(-3,Math.min(3,(v-model.mean[j])/model.scale[j])));
}
function nearest(x,anchors,except=-1) {
    let best=Infinity;
    for(const {z,i} of anchors) {
        if(i===except)continue;
        let d=0;
        for(let j=0;j<x.length && d<best;j++)d+=(x[j]-z[j])**2;
        best=Math.min(best,d);
    }
    return best;
}
export function support(examples,model) {
    const z=examples.map(row=>normalize(row.x,model));
    const n=Math.min(64,z.length);
    const anchors=Array.from({length:n},(_,k)=>{
        const i=Math.round((z.length-1)*k/(n-1));
        return {i,z:z[i]};
    });
    const ds=z.map((row,i)=>nearest(row,anchors,i)).sort((a,b)=>a-b);
    const limit=ds[Math.ceil(.95*ds.length)-1];
    return {anchors,limit};
}

export function evidence(rows) {
    const recent=rows.slice(-40);
    return recent.length>=20 && recent.reduce((a,b)=>a+b,0)-Math.max(...recent)>0;
}

function prepare(src,key) {
    const tape={...src};
    if(dynamic.has(key))tape.settlements=src.barriers;
    if(augmented.has(key)) {
        if(src.extra.length!==src.signals.length || !src.extra_names.length)throw Error('Missing enrichment');
        tape.names=src.names.concat(src.extra_names);
        tape.signals=src.signals.map(([t,x,gate],i)=>[t,x.concat(src.extra[i]),gate]);
    }
    return tape;
}

class Trial extends Replay {
    constructor(src,key,ref) {
        super(prepare(src,key));
        this.key=key;
        this.ref=ref;
    }
    reset() {
        super.reset();
        this.region=null;
        this.byId=new Map();
        this.shadow=[];
        this.trades=[[],[]];
    }
    retrain(t) {
        if(this.key!=='v19' && !augmented.has(this.key))return;
        const before=this.model;
        super.retrain(t);
        if(this.key==='v19' && this.model!==before) {
            this.region=support(this.examples,this.model);
            this.training.at(-1).distanceLimit=this.region.limit;
        }
    }
    learn(i) {
        const {value,entered}=this.answers.get(i);
        if(this.key==='guard' && this.byId.get(i)?.consensus && entered)
            this.shadow.push((value??0)-this.tape.capital/100);
        super.learn(i);
    }
    decision(i) {
        const [t,x,allowed]=this.tape.signals[i];
        if(this.key==='v19') {
            if(!this.model)return;
            super.decision(i);
            const ref=this.forecasts.at(-1);
            ref.distance=nearest(normalize(x,this.model),this.region.anchors);
            ref.familiar=ref.distance<=this.region.limit;
            this.byId.set(i,ref);
            return;
        }
        const ref=this.ref.byId.get(i);
        if(!ref)return;
        if(ref.t!==t || ref.fit>t)throw Error('Unaligned forecast');
        const own=augmented.has(this.key);
        if(own && (!this.model || this.model.at>t))throw Error('Missing fit');
        const prediction=own ? score(this.model,x) : ref.adaptive;
        const ranked=own ? allowed && prediction>=this.model.cutoff : ref.take;
        const consensus=ranked && ref.take && ref.familiar;
        const take=this.key==='crowd' ? ranked :
            this.key==='exits' ? ref.take : this.key==='guard' ? consensus && evidence(this.shadow) : consensus;
        const row={i,t,fit:own?this.model.at:ref.fit,prediction,ranked,consensus,take};
        this.forecasts.push(row);
        this.byId.set(i,row);
        if(take)for(const b of this.books)b.adaptive.request(i,t);
    }
    settle(s) {
        const [at,i,k,value,entered,reason]=s;
        const account=this.books[k].adaptive;
        if(account.pending.has(i) && entered) {
            const pnl=(value??0)-account.stake;
            this.trades[k].push({i,at,pnl,blocked:value===null,
                reason:reason??(value===null?'blocked':'timer')});
        }
        super.settle(s);
    }
    stats(k) {
        const b=this.books[k].adaptive;
        let net=0,peak=0,drawdown=0;
        for(const row of this.trades[k]) {
            net+=row.pnl;
            peak=Math.max(peak,net);
            drawdown=Math.max(drawdown,peak-net);
        }
        if(net!==b.net)throw Error('Trade ledger mismatch');
        return {...b.summary(),drawdown,history:b.history.slice(),trades:this.trades[k].slice()};
    }
    report() {
        const source=this.model?this:this.ref;
        return {model:source?.model??null,training:source?.training.slice()??[],
            examples:source?.examples.length??0,region:this.key==='v19'?this.region:null,
            forecasts:this.forecasts.slice(),accounts:[this.stats(0),this.stats(1)],
            shadowCount:this.shadow.length,qualified:this.key==='guard'?evidence(this.shadow):null};
    }
}

const experts=methods.slice(0,5);

export function leader(history) {
    let choice=null, best=0;
    for(const key of experts) {
        const fills=history.slice(-100).map(row=>row[key]).filter(p=>p!=null);
        if(fills.length<10)continue;
        const value=fills.reduce((a,b)=>a+b,0)-Math.max(0,...fills);
        if(value>best){choice=key;best=value;}
    }
    return choice;
}

// Only matured hypothetical outcomes update the expert weights. Capacity and cash
// are enforced separately in the two simulated pilot accounts.
class Pilot extends Trial {
    constructor(src,trials) {
        super(src,'pilot',trials.v19);
        this.peers=Object.fromEntries(experts.map(k=>[k,trials[k]]));
        // Base and barrier paths have already passed Replay validation independently.
        const combined=[...src.settlements.map(s=>[...s.slice(0,5),null,false]),
                        ...src.barriers.map(s=>[...s.slice(0,6),true])];
        this.tape.settlements=combined.sort((a,b)=>a[0]-b[0]||a[1]-b[1]||a[2]-b[2]);
    }
    reset() {
        super.reset();
        this.recent=[];
        this.resolved=[new Map(),new Map()];
    }
    decision(i) {
        const ref=this.ref.byId.get(i);
        if(!ref)return;
        const chosen=leader(this.recent);
        const take=chosen!==null && this.peers[chosen].byId.get(i).take;
        const row={t:ref.t,i,chosen,take};
        this.byId.set(i,row);
        this.forecasts.push(row);
        if(take)for(const b of this.books)b.adaptive.request(i,row.t);
    }
    settle(s) {
        const [,i,k,value,entered,,usesBarrier]=s;
        if(k===1) {
            const stake=this.tape.capital/100;
            this.resolved[Number(usesBarrier)].set(i,entered?Math.min(stake,(value??0)-stake):null);
        }
        const order=this.byId.get(i);
        if(!order?.take || dynamic.has(order.chosen)!==usesBarrier)return;
        super.settle(s);
        this.answers.delete(i);
    }
    learn(i) {
        const scores={};
        for(const k of experts) {
            const outcome=this.resolved[Number(dynamic.has(k))].get(i);
            if(outcome===undefined)throw Error('Missing matured feedback');
            scores[k]=this.peers[k].byId.get(i)?.take?outcome:null;
        }
        for(const bank of this.resolved)bank.delete(i);
        if(this.byId.has(i)) {
            this.recent.push(scores);
            if(this.recent.length>100)this.recent.shift();
        }
    }
    report() {
        return {...super.report(),model:null,training:[],examples:this.recent.length,
            leader:leader(this.recent),recent:this.recent.slice()};
    }
}

export class Arena {
    constructor(tape) {
        this.tape=tape;
        this.trials={};
        for(const key of methods)this.trials[key]=key==='pilot'?new Pilot(tape,this.trials):new Trial(tape,key,this.trials.v19);
        this.time=tape.start;
    }
    advance(t) {
        for(const key of methods)this.trials[key].advance(t);
        this.time=t;
        return this;
    }
    export() {
        const {key,capital,names,extra_names,live,step}=this.tape;
        const results=Object.fromEntries(methods.map(k=>[k,this.trials[k].report()]));
        return {schema:'qf-arena/1',source:key,asOf:this.time,capital,live,step,execution:false,
            names,extra_names,primary:'blend',results};
    }
}
