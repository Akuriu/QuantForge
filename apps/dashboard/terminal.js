'use strict';
const byId = id => document.getElementById(id);
const paths = {
    search:'M18 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0M16 15l6 6',
    refresh:'M20 10a8 8 0 1 0-1 7M20 4v6h-6',
    candles:'M7 2v5m0 9v6M4 7h6v9H4zM17 2v8m0 8v4m-3-12h6v8h-6z',
    line:'M2 19l7-9 5 4 8-11',
    expand:'M3 9V3h6m6 0h6v6m0 6v6h-6M9 21H3v-6',
    reset:'M3 11l9-8 9 8M6 9v12h12V9',
    copy:'M9 9h11v12H9zM15 5V3H4v12h2'
};
function icon(name) {
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    const path=document.createElementNS(svg.namespaceURI,'path');
    path.setAttribute('d',paths[name]);svg.append(path);
    for(const [key,value] of Object.entries({width:16,height:16,viewBox:'0 0 24 24',fill:'none',
        stroke:'currentColor','stroke-width':1.7,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':true}))
        svg.setAttribute(key,value);
    return svg;
}
document.querySelectorAll('i[data-icon]').forEach(i=>i.append(icon(i.dataset.icon)));
function node(tag,text,cls='') {
    const n=document.createElement(tag);n.className=cls;
    if(text!=null)n.textContent=text;
    return n;
}
const utc=ms=>new Date(ms).toISOString().slice(11,19);
const short=s=>s.slice(0,4)+'…'+s.slice(-4);
const number=n=>typeof n==='number' || (typeof n==='string' && n.trim()) ? Number(n) : NaN;
const valid=n=>Number.isFinite(number(n)) && +n>=0;
const money=n=>valid(n)?'$'+price(+n):'—';
function price(n) {
    if(!valid(n))return '—';
    if(n===0)return '0';
    if(n<1e-7 || n>=1e7)return n.toExponential(3);
    return n.toFixed(Math.max(2,Math.min(10,4-Math.floor(Math.log10(n)))));
}
const formatter=new Intl.NumberFormat('en-US',{notation:'compact',maximumFractionDigits:2});
const compact=n=>valid(n)?'$'+formatter.format(n):'—';
function change(n,tag='span') {
    return node(tag,Number.isFinite(number(n))?(n>0?'+':'')+(+n).toFixed(2)+'%':'—',n>0?'up':n<0?'down':'');
}
function avatar(p) {
    const box=node('span',p.symbol.charAt(0),'avatar');
    if(p.logo) {
        const image=node('img');image.alt='';image.loading='lazy';
        image.onerror=()=>image.remove();image.src=p.logo.split('?')[0]+'?width=64&height=64&quality=95&format=auto';box.append(image);
    }
    return box;
}

const chart=mountChart(price,compact,utc);
const addresses=[
    '5zpyutJu9ee6jFymDGoK7F6S5Kczqtc9FomP3ueKuyA9',
    'FAqh648xeeaTqL7du49sztp9nfj5PjRQrfvaMccyd9cz',
    'Gf6xgf1Th9whv79gkuXqkiPmyEdV5LAKkSHSXxWB9icn',
    'FRhB8L7Y9Qq41qZXYLtC2nw8An1RJfLLxRF2x9RwLLMo',
    'Bzc9NZfMqkXR6fz1DBph7BDf9BroyEf6pnzESP7v5iiw',
    '2uF4Xh61rDwxnG9woyxsVQP7zuA6kLFpb3NvnRQeoiSd',
    '58oQChx4yWmvKdwLLZzBi4ChoCc2fqCUWBkwMihLYQo2',
];
const dex='https://api.dexscreener.com/latest/dex/';
const gecko='https://api.geckoterminal.com/api/v2/networks/solana/';
const isAddress=s=>typeof s==='string' && /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(s);
const ranges={'1m':['minute',1,60],'5m':['minute',5,300],'15m':['minute',15,900],
    '1h':['hour',1,3600],'4h':['hour',4,14400],'1d':['day',1,86400]};
const storageKey='quantforge.favorite-pools.v1';
let saved=[];
try {
    const values=JSON.parse(localStorage.getItem(storageKey));
    if(Array.isArray(values))saved=[...new Set(values.filter(isAddress))].slice(0,20);
} catch { /* Storage is optional in local file viewers. */ }
const pools=new Map();
let current=addresses[0], frame='5m', candles=[], trades=[], showing='Trades', auto=true;
let metadataError='', candleError='', tradeError='', lastRead=0, nextRead=0;
let job, generation=0, lookupJob, listing, fresh=true;
const recent=[], blocked=new Map();

async function request(url, signal) {
    const host=new URL(url).origin;
    if(Date.now()<(blocked.get(host)||0))throw Error('Rate limited · retry later');
    if(host==='https://api.geckoterminal.com') {
        while(recent.length && Date.now()-recent[0]>=60000)recent.shift();
        if(recent.length>=9)throw Error('Request limit · retry in 1 min');
        recent.push(Date.now());
    }
    const controller=new AbortController();
    const cancel=()=>controller.abort();
    signal.addEventListener('abort',cancel,{once:true});
    const timeout=setTimeout(cancel,16000);
    try {
        const res=await fetch(url,{signal:controller.signal,credentials:'omit',redirect:'error',referrerPolicy:'no-referrer'});
        if(res.status===429) {
            const retry=res.headers.get('Retry-After');
            blocked.set(host,Math.max(Date.now()+60000,Date.now()+1000*Number(retry)||Date.parse(retry)||0));
            throw Error('Rate limited · retry later');
        }
        if(!res.ok)throw Error('HTTP '+res.status);
        const reader=res.body.getReader(), decoder=new TextDecoder();
        let size=0, json='';
        for(;;) {
            const {done,value}=await reader.read();
            if(done)break;
            if((size+=value.length)>2_000_000){cancel();throw Error('Response too large');}
            json+=decoder.decode(value,{stream:true});
        }
        return JSON.parse(json+decoder.decode());
    } catch(e) {
        if(e.name==='AbortError')throw Error('Timed out');
        if(e instanceof TypeError)throw Error('Network unavailable');
        if(e instanceof SyntaxError)throw Error('Invalid response');
        throw e;
    } finally {clearTimeout(timeout);signal.removeEventListener('abort',cancel);}
}
const clean=x=>String(x||'?').replace(/[\u0000-\u001f\u202a-\u202e\u2066-\u2069]/g,'').trim().slice(0,12);
function parseGecko(json) {
    if(!Array.isArray(json?.data))throw Error('Invalid pool list');
    const included = new Map((json.included||[]).map(entry=>[entry.id,entry.attributes]));
    const out=new Map();
    for(const entry of json.data) {
        const a=entry?.attributes, rel=entry?.relationships;
        const base=rel?.base_token?.data?.id, quote=rel?.quote_token?.data?.id;
        if(!isAddress(a?.address) || !base?.startsWith('solana_') || !isAddress(base.slice(7)))continue;
        const names=String(a.name||'').split(' / ');
        out.set(a.address,{id:a.address,mint:base.slice(7),symbol:clean(included.get(base)?.symbol||names[0]).toUpperCase(),
            quote:clean(included.get(quote)?.symbol||names[1]).toUpperCase(),dex:clean(rel.dex?.data?.id),
            price:a.base_token_price_usd,cap:a.market_cap_usd,liq:a.reserve_in_usd,vol:a.volume_usd?.h24,
            moves:a.price_change_percentage,buys:a.transactions?.h24?.buys,sells:a.transactions?.h24?.sells,
            created:Date.parse(a.pool_created_at), source:'GeckoTerminal'});
    }
    return [...out.values()];
}
function age(time) {
    const sec=Math.floor((Date.now()-time)/1000);
    if(!Number.isFinite(sec) || sec<0)return 'Age unknown';
    if(sec<60)return sec+'s';
    if(sec<3600)return Math.floor(sec/60)+'m';
    if(sec<86400)return Math.floor(sec/3600)+'h';
    return Math.floor(sec/86400)+'d';
}
function parsePairs(data) {
    if(!Array.isArray(data?.pairs))return [];
    return data.pairs.filter(p=>p?.chainId==='solana' && isAddress(p.pairAddress) &&
        isAddress(p.baseToken?.address) && isAddress(p.quoteToken?.address)).map(p=>({
        id:p.pairAddress,mint:p.baseToken.address,symbol:clean(p.baseToken.symbol).toUpperCase(),
        quote:clean(p.quoteToken.symbol).toUpperCase(),dex:clean(p.dexId),
        logo:/^https:\/\/cdn\.dexscreener\.com\/cms\/images\/[\w-]+(?:\?[^#]*)?$/.test(p.info?.imageUrl)?p.info.imageUrl:null,
        created:p.pairCreatedAt,source:'DEX Screener',price:p.priceUsd,cap:p.marketCap,liq:p.liquidity?.usd,vol:p.volume?.h24,
        moves:p.priceChange,buys:p.txns?.h24?.buys,sells:p.txns?.h24?.sells
    }));
}
function parseTrades(data,mint) {
    if(!Array.isArray(data?.data))throw Error('Invalid trades response');
    const result=[];
    for(const row of data.data.slice(0,300)) {
        const t=row?.attributes;
        if(!t || t.is_anomalous===true)continue;
        const buy=t.to_token_address===mint;
        if(!buy && t.from_token_address!==mint)continue;
        const time=Date.parse(t.block_timestamp);
        if(!Number.isFinite(time))continue;
        result.push({time,side:buy?'buy':'sell',price:buy?t.price_to_in_usd:t.price_from_in_usd,
            amount:buy?t.to_token_amount:t.from_token_amount,total:t.volume_in_usd,hash:t.tx_hash});
    }
    return result.sort((a,b)=>b.time-a.time);
}

function copyButton(label,value) {
    const btn=node('button',label+' '+short(value));
    btn.title=value;btn.append(icon('copy'));
    btn.onclick=async()=>{
        try {await navigator.clipboard.writeText(value);btn.textContent='Copied';
            setTimeout(()=>btn.replaceChildren(label+' '+short(value),icon('copy')),1300);}
        catch {window.prompt(label,value);}
    };
    return btn;
}
function toggleSaved(id) {
    if(saved.includes(id))saved=saved.filter(x=>x!==id);
    else if(saved.length<20)saved.unshift(id);
    else {window.alert('Watchlist full. Remove one of the 20 pools first.');return;}
    try {localStorage.setItem(storageKey,JSON.stringify(saved));} catch {window.alert('Watchlist saved for this session only.');}
    displayMarket();
}
function displayMarket() {
    const p=pools.get(current);
    byId('marketNote').textContent=metadataError;
    const ids=[...new Set([current,...saved,...addresses])];
    const list=byId('pairs');
    list.replaceChildren();
    for(const id of ids) {
        const other=pools.get(id);
        if(!other)continue;
        const row=node('button',null,'pRow'), token=node('span',null,'token');
        if(id===current)row.setAttribute('aria-current','true');
        token.append(avatar(other),node('span',other.symbol));
        row.append(token,node('span',price(number(other.price))),change(other.moves?.h24));
        row.title=other.symbol+'/'+other.quote+' · '+other.dex+' · '+id;
        row.onclick=()=>choose(other);list.append(row);
    }
    const identity=byId('identity'), metrics=byId('metrics'), flow=byId('flow');
    identity.replaceChildren();metrics.replaceChildren();flow.replaceChildren();byId('links').replaceChildren();
    byId('gecko').href='https://www.geckoterminal.com/solana/pools/'+current;
    byId('dex').href='https://dexscreener.com/solana/'+current;
    if(!p) {identity.textContent=metadataError?'Pool unavailable':'Loading pool…';return;}
    const name=node('div'), star=node('button',saved.includes(p.id)?'★':'☆');
    name.append(node('b',p.symbol+' / '+p.quote),node('small',p.dex+' · '+short(p.id)+' · '+p.source));
    star.title=saved.includes(p.id)?'Remove from watchlist':'Add to watchlist';
    star.setAttribute('aria-label',star.title);star.onclick=()=>toggleSaved(p.id);
    if(saved.includes(p.id))star.style.color='#f1c276';
    identity.append(avatar(p),name,star);
    document.title=p.symbol+' / '+p.quote+' · QuantForge';
    for(const [label,value] of [['Price USD',money(p.price)],['24h change',change(p.moves?.h24,'strong')],
        ['Liquidity',compact(p.liq)],['Volume 24h',compact(p.vol)],['Market cap',compact(p.cap)]]) {
        const item=node('div');item.append(node('small',label),typeof value==='string'?node('strong',value):value);metrics.append(item);
    }
    const moves=node('div',null,'change');
    for(const [label,k] of [['5m','m5'],['1h','h1'],['6h','h6'],['24h','h24']]) {
        const cell=node('div');cell.append(node('small',label),change(p.moves?.[k],'strong'));moves.append(cell);
    }
    const labels=node('div',null,'quote'), meter=node('div',null,'meter'), counts=node('div',null,'quote');
    const buys=number(p.buys), sells=number(p.sells), total=buys+sells;
    labels.append(node('small','Buys · 24h'),node('small','Sells · 24h'));
    for(const [value,color] of [[buys,'up'],[sells,'down']]) {
        if(Number.isFinite(total)&&total>0&&buys>=0&&sells>=0) {
            const bar=node('div',null,color);bar.style.width=100*value/total+'%';meter.append(bar);
        }
        counts.append(node('strong',valid(value)?value.toLocaleString('en-US'):'—',color));
    }
    flow.append(moves,labels,meter,counts);
    byId('links').append(copyButton('Mint',p.mint),copyButton('Pool',p.id));
}

function displayTable() {
    const isTrade=showing==='Trades';
    const scroll=byId('rows').closest('.scroll'), pos=scroll.scrollTop;
    byId('side').hidden=!isTrade;
    const headers=isTrade?['Time UTC','Side','Price USD','Amount','Total USD','Explorer']:['Start UTC','Open','High','Low','Close','Volume USD'];
    const head=node('tr');
    for(const text of headers)head.append(node('th',text));
    byId('thead').replaceChildren(head);
    const body=document.createDocumentFragment();
    function row(values) {
        const tr=node('tr');
        for(const v of values) {
            const td=node('td');td.append(v);tr.append(td);
        }
        body.append(tr);
    }
    const error=isTrade?tradeError:candleError;
    if(isTrade) {
        for(const t of trades) {
            if(byId('side').value && byId('side').value!==t.side)continue;
            const buy=t.side==='buy';
            let link='—';
            if(typeof t.hash==='string' && /^[1-9A-HJ-NP-Za-km-z]{64,90}$/.test(t.hash)) {
                link=node('a',short(t.hash)+' ↗');link.href='https://solscan.io/tx/'+t.hash;
                link.target='_blank';link.rel='noopener';
            }
            const stamp=new Date(t.time).toISOString();
            row([stamp.slice(5,10)+' '+utc(t.time),node('span',buy?'Buy':'Sell',buy?'up':'down'),money(t.price),
                valid(t.amount)?formatter.format(t.amount):'—',valid(t.total)?'$'+(+t.total).toFixed(2):'—',link]);
        }
    } else {
        for(const [t,o,h,l,c,v] of [...candles].reverse())
            row([new Date(t*1000).toISOString().slice(0,16).replace('T',' '),price(o),price(h),price(l),price(c),compact(v)]);
    }
    const count=body.childElementCount;
    byId('tableNote').textContent=error || (count?count+' rows':job?'Loading…':'No matching rows');
    byId('rows').replaceChildren(body);scroll.scrollTop=pos;
}
function status() {
    const time=candles.at(-1)?.[0], stale=time && Date.now()/1000-time>2*ranges[frame][2];
    const warning=metadataError||candleError||tradeError;
    byId('chartNote').classList.toggle('cached',!!candles.length);
    byId('chartNote').textContent=candleError||(!time?(job?'Loading GeckoTerminal…':'No candles available'):'');
    byId('status').className=(!warning && time && !stale && !job)?'ok':'';
    const caption = job?'Refreshing…':warning?'Partial data':stale?'Stale bars':lastRead?'Fetched '+utc(lastRead)+' UTC':'No data';
    byId('status').textContent=caption+(time?' · Last bar '+new Date(time*1000).toISOString().slice(5,16).replace('T',' ')+' UTC':'');
    byId('refresh').disabled=!!job;
}
// Keep only the last successful chart in this tab. The cache is never a
// substitute for the live response or a source for the simulation engine.
const chartKey='quantforge.lastChart.v1';
function recoverChart(pool,mint,range,seconds) {
    try {
        const cache=JSON.parse(sessionStorage.getItem(chartKey));
        if(cache?.pool!==pool || cache.mint!==mint || cache.range!==range ||
            !Number.isSafeInteger(cache.timestamp) || Date.now()<cache.timestamp ||
            Date.now()-cache.timestamp > 3600000)return '';
        const data=parseCandles({meta:{base:{address:mint}},
            data:{attributes:{ohlcv_list:cache.rows}}},mint,seconds);
        if(!data.length)return '';
        candles=data;
        chart.update(candles,seconds,true);
        return ' · Cached '+utc(cache.timestamp)+' UTC';
    } catch {return '';}
}
async function refresh(onlyBars=false, justScanned=false) {
    job?.abort();
    const id=++generation, pool=current, range=frame;
    const signal=(job=new AbortController()).signal;
    const [unit,aggregate,seconds]=ranges[range];
    nextRead=Date.now()+30000;
    status();
    const addressList=[...new Set([pool,...addresses,...saved])];
    const old=pools.get(pool);
    const endpoint=gecko+'pools/'+pool;
    async function market() {
        if((onlyBars || justScanned) && old)return old;
        let pairs=[], notice='';
        try {
            const data=await request(dex+'pairs/solana/'+addressList.join(','),signal);
            pairs=parsePairs(data).filter(p=>addressList.includes(p.id));
        } catch(e) {notice='DEX Screener · '+e.message;}
        if(id!==generation)return;
        const missing=(pairs.length?[...new Set([pool,...saved])]:addressList)
            .filter(key=>!pairs.some(p=>p.id===key));
        if(missing.length) {
            try {
                const extra=await request(gecko+'pools/multi/'+missing.join(',')+'?'+include,signal);
                pairs.push(...parseGecko(extra).filter(p=>missing.includes(p.id)));
            } catch(e) {notice='Pool lookup · '+e.message;}
        }
        if(id!==generation)return;
        pools.clear();
        for(const p of pairs)pools.set(p.id,p);
        if(!pools.has(pool)) {
            notice=(notice || 'Pool missing')+(old?' · Previous quote':'');
            if(old)pools.set(pool,old);
        }
        metadataError=notice;
        if(!notice)lastQuote=Date.now();
        quoteClock(lastQuote,notice?'Delayed':'');
        displayMarket();
        return pools.get(pool);
    }
    const pair=market();
    // Start independent reads together. Always match token orientation before rendering.
    async function bars() {
        try {
            const [payload,p]=await Promise.all([request(endpoint+'/ohlcv/'+unit+'?aggregate='+aggregate+'&limit=200&currency=usd',signal),pair]);
            if(id!==generation)return;
            if(!p)throw Error('Select a known Solana pool');
            const parsed=parseCandles(payload,p.mint,seconds);
            if(!parsed.length)throw Error('No candles for '+range);
            candles=parsed;candleError='';chart.update(candles,seconds,fresh);fresh=false;
            try {
                sessionStorage.setItem(chartKey,JSON.stringify({pool,mint:p.mint,range,rows:parsed,timestamp:Date.now()}));
            } catch { /* Optional, bounded to one chart. */ }
        } catch(e) {
            if(id!==generation)return;
            const mint=pools.get(pool)?.mint;
            const cached=!candles.length && mint ? recoverChart(pool,mint,range,seconds) : '';
            candleError=e.message+(cached || (candles.length?' · Previous bars':''));
        }
        status();displayTable();
    }
    async function tape() {
        try {
            const [payload,p]=await Promise.all([request(endpoint+'/trades',signal),pair]);
            if(id!==generation)return;
            if(!p)throw Error('Unknown pool');
            trades=parseTrades(payload,p.mint);tradeError='';
        } catch(e) {
            if(id!==generation)return;
            tradeError=e.message+(trades.length?' · Previous trades':'');
        }
        displayTable();
    }
    await Promise.all([pair,bars(),...(!onlyBars?[tape()]:[])]);
    if(id!==generation)return;
    job=null;lastRead=Date.now();nextRead=lastRead+30000;
    displayTable();status();
}
let priceRefresh=false, lastQuote=0;
function quoteClock(timestamp,message='') {
    byId('quoteClock').textContent=(timestamp?'Quote fetched '+utc(timestamp)+' UTC · ':'')+
        (message||'Price checks 5s · Bars 30s');
}
async function refreshPrice() {
    if(job || priceRefresh || !auto || document.hidden)return;
    const pool=current, id=generation;
    priceRefresh=true;
    try {
        const ids=[...new Set([pool,...addresses,...saved])];
        const data=await request(dex+'pairs/solana/'+ids.join(','),new AbortController().signal);
        if(id!==generation || current!==pool || !auto)return;
        const pairs=parsePairs(data).filter(p=>ids.includes(p.id));
        for(const p of pairs)pools.set(p.id,p);
        if(pairs.some(p=>p.id===pool)) {
            lastQuote=Date.now();metadataError='';quoteClock(lastQuote);
        } else quoteClock(lastQuote,'Waiting for DEX indexing');
        displayMarket();
    } catch (e) {
        if(id===generation)quoteClock(lastQuote,'Price delay · '+e.message);
    } finally {priceRefresh=false;}
}
setInterval(refreshPrice,5000);
function clearBars() {
    fresh=true;candles=[];candleError='';lastRead=0;
    chart.update([],ranges[frame][2],true);
    byId('rows').closest('.scroll').scrollTop=0;
}
function choose(p) {
    byId('picker').close();
    if(current===p.id && !metadataError)return;
    current=p.id;lastQuote=0;quoteClock(0);pools.set(current,p);trades=[];tradeError=metadataError='';
    clearBars();displayMarket();displayTable();
    // Use the scanner quote immediately. A newly indexed pool may not
    // have reached the other provider, and chart reads take priority.
    refresh(false,p.source==='GeckoTerminal');
}

const picker=byId('picker');
let feedPage=1, nextScan=0;
// Keep a short, deduplicated history in memory while the scanner is open.
// Paging is a moving window, so even overlapping pages cannot prove coverage.
let observed=new Map(), latest=new Set();
async function discoveries(first, signal) {
    let batch=first, overlap=false, partial=false;
    const ids=new Set();
    for(let page=1;page<=3;page++) {
        if(signal.aborted)return;
        for(const p of parseGecko(batch)) {
            if(latest.has(p.id))overlap=true;
            ids.add(p.id);observed.set(p.id,p);
        }
        if(!latest.size || overlap || batch.data.length<20)break;
        if(page===3 || recent.length>=7) {partial=true;break;}
        try {batch=await request(gecko+'new_pools?'+include+'&page='+(page+1),signal);}
        catch {partial=true;break;}
    }
    if(signal.aborted)return;
    const sorted=[...observed.values()].sort((a,b)=>(b.created||0)-(a.created||0)).slice(0,120);
    observed=new Map(sorted.map(p=>[p.id,p]));
    if(ids.size)latest=ids;
    return {sorted,partial};
}
const feeds={'New pools':'new_pools',Trending:'trending_pools'};
const include='include=base_token,quote_token,dex';
function results(items,mode) {
    byId('results').replaceChildren();
    byId('feedback').textContent=items.length?items.length+' Solana pools · Age since pool creation · 24h volume':
        mode==='Watchlist'?'Star a pool in the terminal to save it here.':'No Solana pools found.';
    if(feeds[mode])byId('feedback').textContent+=' · GeckoTerminal sample, all token types';
    for(const p of items) {
        const button=node('button'), desc=node('div'), values=node('span',compact(p.vol));
        desc.append(node('b',p.symbol+' / '+p.quote),node('small',p.dex+' · '+short(p.id)+' · '+age(p.created)));
        values.append(node('small','Liq '+compact(p.liq)));
        button.append(avatar(p),desc,values);
        button.title=p.id+' · '+p.mint;
        button.onclick=()=>choose(p);
        byId('results').append(button);
    }
}
async function openPicker(mode,query='',page=1,silent=false) {
    lookupJob?.abort();
    const signal=(lookupJob=new AbortController()).signal;
    listing=mode;feedPage=page;nextScan=Date.now()+30000;
    byId('modalTitle').textContent=feeds[mode]?'Solana scanner':mode;
    byId('lookup').hidden=mode==='Watchlist';
    byId('feeds').hidden=!feeds[mode];
    byId('prev').disabled=page===1;
    byId('next').disabled=true;
    byId('pageNo').textContent='Page '+page;
    for(const id of ['newPools','trending'])byId(id).setAttribute('aria-pressed',String(byId(id).textContent===mode));
    if(!silent) {byId('query').value=query;picker.scrollTop=0;}
    if(!picker.open)picker.showModal();
    if(mode==='Search Solana')byId('query').focus();
    if(mode==='Watchlist') {
        results(saved.map(id=>pools.get(id)).filter(Boolean),mode);
        for(const id of saved.filter(id=>!pools.has(id))) {
            const remove=node('button','Unavailable · '+short(id)+' · Remove');
            remove.onclick=()=>{toggleSaved(id);openPicker('Watchlist');};
            byId('results').append(remove);
            byId('feedback').textContent='Some saved pools are unavailable. Refresh the terminal to retry.';
        }
        return;
    }
    if(!query && !feeds[mode]) {results([...pools.values()],'Loaded pools');return;}
    if(!silent){byId('feedback').textContent='Searching…';byId('results').replaceChildren();}
    try {
        let pairs,partial=false;
        if(query) {
            const q=encodeURIComponent(query);
            pairs=parsePairs(await request(dex+'search?q='+q,signal));
            if(isAddress(query))pairs=pairs.filter(p=>p.mint===query || p.id===query);
            if(!pairs.length && !signal.aborted)
                pairs=parseGecko(await request('https://api.geckoterminal.com/api/v2/search/pools?network=solana&query='+q+'&'+include,signal));
            if(isAddress(query))pairs=pairs.filter(p=>p.mint===query || p.id===query);
            pairs.sort((a,b)=>(+b.vol||0)-(+a.vol||0));
        } else {
            const data=await request(gecko+feeds[mode]+'?'+include+'&page='+page,signal);
            if(signal.aborted)return;
            if(mode==='New pools' && page===1) {
                const sample=await discoveries(data,signal);
                if(signal.aborted)return;
                pairs=sample.sorted;
                partial=sample.partial;
            } else pairs=parseGecko(data);
            byId('next').disabled=data.data.length<20;
        }
        if(!signal.aborted) {
            results(pairs,mode);
            if(mode==='New pools' && page===1)
                byId('feedback').textContent+=partial?' · Gap possible':' · Recent observations';
        }
    } catch(e) {
        if(!signal.aborted)byId('feedback').textContent=e.message+(silent?' · Previous results':' · Please try again later.');
    }
}
byId('newPools').onclick=()=>openPicker('New pools');
byId('trending').onclick=()=>openPicker('Trending');
byId('next').onclick=()=>openPicker(listing,'',feedPage+1);
byId('prev').onclick=()=>openPicker(listing,'',Math.max(1,feedPage-1));
byId('lookup').onsubmit=e=>{
    e.preventDefault();
    const query=byId('query').value.trim();
    if(query.length>=2)openPicker('Search Solana',query);
    else byId('feedback').textContent='Enter at least two characters.';
};
picker.onclose=()=>{lookupJob?.abort();observed.clear();latest.clear();};
byId('close').onclick=()=>picker.close();
byId('terminal').onclick=()=>{picker.close();chart.reset();window.scrollTo(0,0);};
byId('scanner').onclick=()=>openPicker('New pools');
byId('favorites').onclick=()=>openPicker('Watchlist');
byId('find').onclick=byId('add').onclick=()=>openPicker('Search Solana');
document.addEventListener('keydown',e=>{
    if(picker.open || byId('stream').open)return;
    if(e.key==='/'&&!e.ctrlKey&&!e.metaKey){e.preventDefault();openPicker('Search Solana');}
    if(e.key==='Escape'&&document.body.classList.contains('wide'))byId('expand').click();
});
function tabs(id,select) {
    const group=byId(id);
    for(const btn of group.children)btn.onclick=()=>{
        if(btn.getAttribute('aria-pressed')==='true')return;
        for(const b of group.children)b.setAttribute('aria-pressed',String(b===btn));
        select(btn.textContent);
    };
}
tabs('intervals',value=>{
    frame=value;clearBars();displayTable();
    refresh(!job && !!pools.get(current) && !tradeError && !metadataError);
});
tabs('switcher',value=>{showing=value;displayTable();byId('rows').closest('.scroll').scrollTop=0;});
byId('side').onchange=displayTable;
byId('refresh').onclick=()=>refresh();
byId('auto').onclick=()=>{
    auto=!auto;byId('auto').setAttribute('aria-pressed',String(auto));
    byId('auto').textContent=auto?'Auto · 5s':'Auto off';
};
setInterval(()=>{
    if(document.hidden)return;
    if(auto && picker.open && feeds[listing] && feedPage===1 && Date.now()>=nextScan)
        openPicker(listing,'',1,true);
    if(auto && !job && Date.now()>=nextRead)refresh();
    else status();
},3000);
displayMarket();refresh();displayTable();
