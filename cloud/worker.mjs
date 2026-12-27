import { Shadow } from './forward.mjs';
import { collect } from './attention.mjs';
import { DurableObject } from 'cloudflare:workers';
import '../apps/dashboard/launches.js';
import { Cohort, backoff } from './cohort.mjs';
import { samples, normalizePools } from './samples.mjs';

const launch=globalThis.QFLaunches;
const enabled=env=>typeof env.QF_PASSWORD==='string' && /^[!-~]{20,128}$/.test(env.QF_PASSWORD);
const feed=env=>env.FEED.get(env.FEED.idFromName('solana-v1'));
const noCache={'Cache-Control':'private, no-store', 'X-Content-Type-Options':'nosniff'};
const files=new Set(['/terminal.css','/chart.js','/terminal.js','/launches.js','/live.js']);
const encode=s=>new TextEncoder().encode(s);

export default {
    async fetch(req,env) {
        if(!enabled(env))return new Response('Collector disabled. Configure QF_PASSWORD.',{status:503});
        if(req.method!=='GET')return new Response(null,{status:405});
        const expected=encode('Basic '+btoa('qf:'+env.QF_PASSWORD));
        const supplied=encode(req.headers.get('authorization')||'');
        if(supplied.length!==expected.length || !crypto.subtle.timingSafeEqual(supplied,expected))
            return new Response('Private terminal',{status:401,headers:{...noCache,'WWW-Authenticate':'Basic realm="QuantForge"'}});
        const url=new URL(req.url);
        if(['/events','/health','/archive','/history','/shadow','/attention'].includes(url.pathname)) {
            if(req.headers.has('Origin') && req.headers.get('Origin')!==url.origin)
                return new Response(null,{status:403});
            return feed(env).fetch(url.href);
        }
        if(url.pathname==='/')url.pathname='/terminal.html';
        else if(!files.has(url.pathname))return new Response(null,{status:404});
        const asset=await env.ASSETS.fetch(url);
        const response=new Response(asset.body,asset);
        for(const [k,v] of Object.entries(noCache))response.headers.set(k,v);
        response.headers.set('X-Frame-Options','DENY');
        if(url.pathname!=='/terminal.html')return response;
        return new HTMLRewriter().on('html',{element(el){el.setAttribute('data-feed','cloud');}}).transform(response);
    },
    async scheduled(_,env) {
        // Watchdog for cold starts, updates and failed alarms, independent of viewers.
        if(enabled(env))await feed(env).fetch('https://internal/wake');
    }
};

const keepMs=48*3600_000;
const period=10000;
const sqlSchema='CREATE TABLE IF NOT EXISTS batches (t INTEGER PRIMARY KEY, payload TEXT NOT NULL)';
export class SolanaFeed extends DurableObject {
    constructor(ctx,env) {
        super(ctx,env);
        this.db=ctx.storage.sql;
        this.db.exec(sqlSchema);
        this.db.exec('CREATE TABLE IF NOT EXISTS history (t INTEGER PRIMARY KEY, payload TEXT NOT NULL)');
        this.db.exec('CREATE TABLE IF NOT EXISTS checkpoint (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)');
        const savedState=this.db.exec('SELECT payload FROM checkpoint WHERE id=1').toArray()[0];
        const state=savedState?JSON.parse(savedState.payload):{};
        this.cohort=new Cohort(state.cohort);
        this.shadow=new Shadow(state.shadow);
        this.attention=state.attention??null;
        this.nextAttention=state.nextAttention??0;
        this.db.exec('CREATE TABLE IF NOT EXISTS shadow (t INTEGER PRIMARY KEY, payload TEXT NOT NULL)');
        this.lastWindow=state.lastWindow??null;
        this.totalDropped=state.totalDropped||0;
        this.socket=null;
        this.viewers=new Set();
        this.buffer=[];
        this.seen=new Set();
        this.latest=[];
        this.targets=new Map(state.targets||[]);
        this.dropped=0;
        this.retry=0;this.failures=0;this.nextDex=state.nextDex||0;this.nextPools=state.nextPools||0;
        this.last=0;this.opened=0;
        this.state='starting';this.error='';
        this.dexState=this.poolState='pending';
        const prev=this.db.exec('SELECT t,payload FROM batches ORDER BY t DESC LIMIT 12').toArray();
        this.saved=prev[0]?.t||null;
        for(const batch of prev.reverse()) {
            const data=JSON.parse(batch.payload);
            for(const e of data.events){this.remember(e,true);if(!savedState)this.target(e.mint);}
            if(!savedState)for(const p of data.pools)this.target(p.mint);
        }
    }
    target(mint) {
        if(!launch.valid(mint))return;
        if(!this.targets.has(mint))this.targets.set(mint,Date.now());
        if(this.targets.size>300)this.targets.delete(this.targets.keys().next().value);
    }
    remember(event,restored=false) {
        const key=launch.key(event);
        if(this.seen.has(key))return false;
        this.seen.add(key);
        if(this.seen.size>2048)this.seen.delete(this.seen.values().next().value);
        this.latest.unshift(event);
        if(this.latest.length>100)this.latest.pop();
        if(!restored)this.target(event.mint);
        if(!restored && event.kind==='migration')this.shadow.admit(event.mint,event.received);
        if(!restored && event.kind==='create')this.cohort.admit(event.mint,event.received);
        return true;
    }
    send(data) {
        const body=encode('data: '+JSON.stringify(data)+'\n\n');
        for(const client of this.viewers) {
            try {
                if(client.desiredSize<=0){client.close();this.viewers.delete(client);}
                else client.enqueue(body);
            } catch {this.viewers.delete(client);}
        }
    }
    health() {
        return {shadow:this.shadow.health(),attentionAt:this.attention?.observed??null,
            state:this.state,streamError:this.error,lastEvent:this.last||null,saved:this.saved,
            pinned:this.cohort.pinned.size,lastWindow:this.lastWindow,totalDropped:this.totalDropped,
            pending:this.buffer.length,droppedSinceFlush:this.dropped,tracked:this.targets.size,
            dex:this.dexState,pools:this.poolState,retry:this.retry||null,now:Date.now()};
    }
    fail(reason) {
        const ws=this.socket;this.socket=null;
        this.error=reason;this.state='retrying';
        this.retry=Date.now()+Math.min(120000,5000*2**Math.min(5,this.failures++));
        try {ws?.close();} catch {}
        this.send({health:this.health()});
    }
    ensureSocket() {
        if(this.socket && Date.now()-this.opened>30000 && this.state==='connecting')this.fail('Connection timeout');
        if(this.socket && Date.now()-Math.max(this.last,this.opened)>180000)this.fail('No recent events');
        if(this.socket || Date.now()<this.retry)return;
        this.opened=Date.now();this.state='connecting';this.retry=0;
        try {
            const ws=this.socket=new WebSocket(launch.url);
            ws.addEventListener('open',()=>{
                if(this.socket!==ws)return;
                try {launch.subscribe(ws);this.state='subscribed';} catch {this.fail('Subscription failed');}
            });
            ws.addEventListener('message',({data})=>{
                if(this.socket!==ws)return;
                const event=launch.parse(data,Date.now());
                if(!event || !this.remember(event))return;
                this.last=event.received;this.failures=0;this.error='';this.state='receiving';
                if(this.buffer.length<80)this.buffer.push(event);else this.dropped++;
                this.send({event});
            });
            for(const type of ['error','close'])ws.addEventListener(type,()=>{
                if(this.socket===ws)this.fail('Socket '+type);
            });
        } catch {this.fail('Connection failed');}
    }
    async read(url) {
        const res=await fetch(url,{signal:AbortSignal.timeout(6000),redirect:'error'});
        if(!res.ok){
            const error=Error('HTTP '+res.status);
            const retry=res.headers.get('Retry-After');
            error.until=backoff(retry,Date.now());
            throw error;
        }
        const reader=res.body.getReader(),decoder=new TextDecoder();
        let size=0,text='';
        for(;;) {
            const {done,value}=await reader.read();
            if(done)break;
            if((size+=value.length)>1500000){await reader.cancel();throw Error('Response limit');}
            text+=decoder.decode(value,{stream:true});
        }
        return JSON.parse(text+decoder.decode());
    }
    async pools(now) {
        if(now<this.nextPools)return [];
        this.nextPools=now+30000;
        try {
            const data=await this.read('https://api.geckoterminal.com/api/v2/networks/solana/new_pools');
            const rows=normalizePools(data);
            for(const p of rows)this.target(p.mint);
            this.poolState='ok';return rows;
        } catch(e){this.poolState=e.until?e.message:'unavailable';this.nextPools=e.until||now+60000;return [];}
    }
    async quotes(now) {
        if(now<this.nextDex)return [];
        const planned=this.cohort.requests(now,this.targets);
        const first=planned.filter(m=>this.cohort.pinned.has(m));
        const mints=[...new Set([...first,...this.shadow.requests(),...planned])].slice(0,30);
        if(!mints.length)return [];
        try {
            const data=await this.read('https://api.dexscreener.com/tokens/v1/solana/'+mints.join(','));
            const rows=samples(data,mints);this.dexState='ok';return rows;
        } catch(e){this.dexState=e.until?e.message:'unavailable';this.nextDex=e.until||now+60000;return [];}
    }
    async refreshAttention(now) {
        if(now<this.nextAttention)return null;
        this.nextAttention=now+300000;
        return collect(async url=>{
            try {return await this.read(url);}
            catch(e){this.nextAttention=Math.max(this.nextAttention,e.until||0);throw e;}
        });
    }
    async alarm() {
        if(!enabled(this.env)){this.socket?.close();return;}
        await this.ctx.storage.setAlarm(Date.now()+period);
        this.ensureSocket();
        const now=Date.now();
        const [pools,quotes,attention]=await Promise.all([
            this.pools(now),this.quotes(now),this.refreshAttention(now)]);
        if(attention)this.attention=attention;
        const t=Date.now();
        const prior=this.shadow.save();
        const trial=new Shadow(structuredClone(prior));
        const journal=trial.update(t,quotes,this.attention);
        const completed=this.cohort.collect(t,quotes,this.dexState!=='ok',this.dropped);
        this.totalDropped+=this.dropped;
        if(completed) {
            this.db.exec('INSERT INTO history(t,payload) VALUES(?,?)',completed.end,JSON.stringify(completed));
            this.db.exec('DELETE FROM history WHERE t<?',t-14*86400_000);
            this.lastWindow=completed.end;
        }
        const state={shadow:trial.save(),attention:this.attention,nextAttention:this.nextAttention,
            cohort:this.cohort.snapshot(),targets:[...this.targets],lastWindow:this.lastWindow,
            nextDex:this.nextDex,nextPools:this.nextPools,totalDropped:this.totalDropped};
        this.ctx.storage.transactionSync(()=>{
            if(journal.length||attention) {
                this.db.exec('INSERT INTO shadow(t,payload) VALUES(?,?)',t,
                    JSON.stringify({saved:t,events:journal,attention,ledger:trial.health()}));
                this.db.exec('DELETE FROM shadow WHERE t<?',t-14*86400_000);
            }
            this.db.exec('INSERT OR REPLACE INTO checkpoint(id,payload) VALUES(1,?)',JSON.stringify(state));
        });
        this.shadow=trial;
        const payload=JSON.stringify({events:this.buffer,pools,quotes,dropped:this.dropped,health:this.health()});
        this.db.exec('INSERT INTO batches(t,payload) VALUES(?,?)',t,payload);
        this.db.exec('DELETE FROM batches WHERE t IN (SELECT t FROM batches WHERE t < ? ORDER BY t LIMIT 100)',t-keepMs);
        this.saved=t;this.buffer=[];this.dropped=0;
        this.send({health:this.health()});
    }
    async fetch(req) {
        const url=new URL(req.url);
        if(!enabled(this.env))return new Response(null,{status:503});
        if(url.pathname==='/attention')return Response.json(this.attention??{observed:null},{headers:noCache});
        if(url.pathname==='/shadow'||url.pathname==='/history') {
            const paper=url.pathname==='/shadow';
            const cursor=url.searchParams.get('after')??'0';
            if(!/^\d+$/.test(cursor)||!Number.isSafeInteger(Number(cursor)))return new Response('Invalid cursor',{status:400});
            const sql=paper?'SELECT t,payload FROM shadow WHERE t>? ORDER BY t LIMIT 60':
                'SELECT t,payload FROM history WHERE t>? ORDER BY t LIMIT 60';
            const rows=this.db.exec(sql,Number(cursor)).toArray();
            return new Response(rows.map(r=>r.payload+'\n').join(''),{headers:{...noCache,
                'Content-Type':'application/x-ndjson','Content-Disposition':paper?'attachment; filename="shadow.ndjson"':'attachment; filename="cohort.ndjson"',
                'X-Next-Cursor':String(rows.at(-1)?.t??cursor)}});
        }
        if(url.pathname==='/archive') {
            const after=Number(url.searchParams.get('after')||0);
            if(!Number.isSafeInteger(after)||after<0)return new Response('Invalid cursor',{status:400});
            const rows=this.db.exec('SELECT t,payload FROM batches WHERE t>? ORDER BY t LIMIT 60',after).toArray();
            const text=rows.map(({t,payload})=>JSON.stringify({saved:t,...JSON.parse(payload)})+'\n').join('');
            return new Response(text,{headers:{...noCache,'Content-Type':'application/x-ndjson',
                'Content-Disposition':'attachment; filename="quantforge.ndjson"','X-Next-Cursor':String(rows.at(-1)?.t||after)}});
        }
        if(url.pathname==='/health')return Response.json(this.health(),{headers:noCache});
        if(!await this.ctx.storage.getAlarm())await this.ctx.storage.setAlarm(Date.now()+1000);
        this.ensureSocket();
        if(url.pathname!=='/events')return new Response(null,{status:204});
        if(this.viewers.size>=6)return new Response('Too many tabs',{status:429});
        let client;
        const stream=new ReadableStream({
            start:c=>{client=c;this.viewers.add(c);c.enqueue(encode('data: '+JSON.stringify({recent:this.latest,health:this.health()})+'\n\n'));},
            cancel:()=>this.viewers.delete(client)
        },{highWaterMark:32});
        return new Response(stream,{headers:{...noCache,'Content-Type':'text/event-stream','X-Accel-Buffering':'no'}});
    }
}
