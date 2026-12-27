// Public attention is context only. Never fetch linked metadata or treat ads as demand.
import '../apps/dashboard/launches.js';
const {valid}=globalThis.QFLaunches;
export const sources={
    profiles:'https://api.dexscreener.com/token-profiles/latest/v1',
    boosts:'https://api.dexscreener.com/token-boosts/latest/v1',
    posts:'https://mastodon.social/api/v1/timelines/tag/pumpfun?limit=40'
};
const mints=/(?<![1-9A-HJ-NP-Za-km-z])[1-9A-HJ-NP-Za-km-z]{28,40}pump(?![1-9A-HJ-NP-Za-km-z])/g;
const safeTime=n=>Number.isSafeInteger(n)&&n>=0;

export function summarize(records,cutoff) {
    if(!Array.isArray(records)||records.length>10000||!safeTime(cutoff))throw Error('Invalid capture');
    const groups=new Map(), seen=new Set();
    for(const row of records) {
        const {mint,source,author,text,id,published,received}=row||{};
        if(!valid(mint)||!['x','telegram','mastodon'].includes(source)
           ||![author,text,id].every(s=>typeof s==='string' && s.length>0 && s.length<=8192)
           ||!safeTime(received)||!safeTime(published)||published>received||received>cutoff||
           published<=cutoff-600000)continue;
        const key=JSON.stringify([source,id,mint]);
        if(seen.has(key))continue;
        seen.add(key);
        if(!groups.has(mint))groups.set(mint,{authors:new Set(),copies:new Set(),recent:0,previous:0});
        const g=groups.get(mint);
        g.authors.add(JSON.stringify([source,author]));
        const normalized=text.toLowerCase().replace(/https?:\/\/\S+/g,'').replace(/\s+/g,' ').trim();
        if(normalized)g.copies.add(normalized);
        if(published>cutoff-300000)g.recent++;else g.previous++;
    }
    return [...groups].map(([mint,g])=>{
        const mentions=g.recent+g.previous;
        return {mint,mentions,authors:g.authors.size,distinctTexts:g.copies.size,
            recent:g.recent,previous:g.previous,
            duplicateHeavy:mentions>=3 && 2*g.copies.size<=mentions,
            rising:g.recent>=3 && g.recent>2*g.previous && g.authors.size>=3 && g.copies.size>=3};
    });
}

export function snapshot(data, now) {
    const byMint=new Map();
    function entry(mint) {
        if(!byMint.has(mint))byMint.set(mint,{mint});
        return byMint.get(mint);
    }
    for(const p of (data.profiles||[]).slice(0,100)) {
        if(p?.chainId!=='solana'||!valid(p.tokenAddress))continue;
        const links=Array.isArray(p.links)?p.links:[];
        entry(p.tokenAddress).links=[...new Set(links.map(l=>l?.type)
            .filter(t=>['twitter','telegram','discord','tiktok','instagram'].includes(t)))].sort();
    }
    for(const p of (data.boosts||[]).slice(0,100)) {
        if(p?.chainId!=='solana'||!valid(p.tokenAddress))continue;
        entry(p.tokenAddress).paidPlacement=true;
    }
    const records=[];
    for(const p of (data.posts||[]).slice(0,40)) {
        if(p?.visibility!=='public'||p.reblog||typeof p.content!=='string')continue;
        const text=p.content.slice(0,8192).replace(/<[^>]*>/g,' ');
        for(const mint of (text.match(mints)||[]).slice(0,5)) {
            records.push({mint,source:'mastodon',id:p.id,author:p.account?.id,text,
                received:now,published:Date.parse(p.created_at)});
        }
    }
    for(const {mint,...g} of summarize(records,now))entry(mint).mentions=g;
    return {observed:now,counts:Object.fromEntries(Object.keys(sources).map(k=>
        [k,Array.isArray(data[k])?data[k].length:null])),tokens:[...byMint.values()]};
}

export async function collect(read) {
    const data={};
    await Promise.all(Object.entries(sources).map(async ([name,url])=>{
        try {
            const rows=await read(url);
            if(Array.isArray(rows))data[name]=rows;
        } catch { /* Missing providers are retained as null coverage. */ }
    }));
    return snapshot(data,Date.now());
}
