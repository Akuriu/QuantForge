// V18. A separate receipt-time paper control. Missing order flow cannot activate V14.
import '../apps/dashboard/launches.js';
const {valid}=globalThis.QFLaunches;
const stake=1000, initial=100000;
const finite=(v)=>typeof v==='string'&&v.length<=80&&Number.isFinite(+v)&&+v>0;
function priceUnits(value) {
    if(!finite(value)||+value>1e9)return null;
    const matched=/^(\d+)(?:\.(\d+))?(?:e([+-]?\d+))?$/i.exec(value);
    if(!matched)return null;
    const [,int,frac='',exp='0']=matched;
    const offset=12+Number(exp)-frac.length;
    if(Math.abs(offset)>100)return null;
    const mantissa=BigInt(int+frac);
    const units=offset<0?mantissa/(10n**BigInt(-offset)):mantissa*10n**BigInt(offset);
    return units>0n?units:null;
}
export class Shadow {
    constructor(state={}) {
        this.jobs=new Map(state.jobs||[]);
        this.seen=new Map(state.seen||[]);
        this.positions=new Map(state.positions||[]);
        this.cash=state.cash??initial;
        this.realized=state.realized??0;
        this.counts=state.counts||{};
        this.last=state.last??0;
        this.cursor=state.cursor??0;
    }
    save() {
        return {...this,jobs:[...this.jobs],seen:[...this.seen],positions:[...this.positions]};
    }
    count(reason) {this.counts[reason]=(this.counts[reason]||0)+1;}
    admit(mint,t) {
        if(!valid(mint)||!Number.isSafeInteger(t)||t<0||this.seen.has(mint)||this.jobs.has(mint)
           ||this.positions.has(mint))return;
        this.seen.set(mint,t);
        if(this.seen.size>512)this.seen.delete(this.seen.keys().next().value);
        if(this.jobs.size>=24){this.count('overflow');return;}
        this.jobs.set(mint,{t,stage:'wait'});
        this.count('admitted');
    }
    requests() {
        // A recovery request may observe an expired order but cannot retroactively fill it.
        const items=[...this.jobs.keys()];
        if(!items.length)return [];
        const i=this.cursor%items.length;
        this.cursor+=8;
        return items.concat(items).slice(i,i+Math.min(items.length,8));
    }
    health() {
        return {schema:'qf-proxy/1',mode:'paper_only',flowModel:'disabled_missing_swaps',
            last:this.last,tracked:this.jobs.size,cashCents:this.cash,realizedCents:this.realized,
            positions:this.positions.size,counts:{...this.counts}};
    }
    update(t,quotes,ads) {
        if(!Number.isSafeInteger(t)||t<this.last)throw Error('Clock reversed');
        if(t===this.last)return [];
        this.last=t;
        const events=[],lookup=new Map(quotes.map(q=>[q.mint,q]));
        for(const [mint,job] of this.jobs) {
            if(t<job.t)continue;
            const row=lookup.get(mint);
            const px=priceUnits(row?.priceUsd);
            const depth=finite(row?.liquidityUsd)?+row.liquidityUsd:0;
            const usable=px!==null&&valid(row?.pool);
            const mark=(reason,more={})=>{
                this.count(reason);
                events.push({mint,t,reason,created:job.t,...more});
            };
            const end=(reason,more)=>{mark(reason,more);this.jobs.delete(mint);};
            if(job.stage==='wait') {
                if(t-job.t>50000){end('no_observation');continue;}
                if(t-job.t<30000||!usable)continue;
                if(depth<5000){end('thin');continue;}
                if(this.positions.size>=3||this.cash<stake||this.realized<=-6*stake){
                    end('risk_limit');continue;
                }
                // Costs included in debit. Reservation is persisted before any possible fill.
                this.cash-=stake;
                this.positions.set(mint,{stage:'reserved'});
                Object.assign(job,{stage:'entry',at:t,pool:row.pool});
                const coverage=ads&&ads.observed<=t&&t-ads.observed<600000;
                const tag=coverage?ads.tokens.find(p=>p.mint===mint):null;
                mark('reserved',{pool:job.pool,attention:tag||null});
            } else if(job.stage==='entry') {
                if(t-job.at<2000)continue;
                if(t-job.at>30000 || (usable&&(job.pool!==row.pool||depth<5000))) {
                    this.positions.delete(mint);this.cash+=stake;end('cancelled');continue;
                }
                if(!usable)continue;
                job.stage='held';job.price=String(px);job.filled=t;
                this.positions.set(mint,{stage:'held',pool:job.pool,price:job.price,filled:t});
                mark('entry',{price:job.price});
            } else if(job.stage==='held') {
                if(t-job.filled<122000)continue;
                if(t-job.filled>180000) {
                    this.positions.get(mint).stage='blocked';
                    end('blocked');continue;
                }
                if(!usable||job.pool!==row.pool||depth<1000)continue;
                // 155 bps per side. One final floor. Never turn a huge feed error into cash.
                const proceeds=BigInt(stake)*px*9845n/(BigInt(job.price)*10155n);
                if(proceeds>BigInt(Number.MAX_SAFE_INTEGER-this.cash))continue;
                const cents=Number(proceeds);
                this.positions.delete(mint);this.cash+=cents;this.realized+=cents-stake;
                end('exit',{price:String(px),cents});
            }
        }
        if(this.cash!==initial+this.realized-stake*this.positions.size||this.cash<0)
            throw Error('Unreconciled proxy ledger');
        return events;
    }
}
