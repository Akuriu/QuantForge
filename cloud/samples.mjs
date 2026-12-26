import '../apps/dashboard/launches.js';
const {valid}=globalThis.QFLaunches;
function decimal(value) {
    if(typeof value==='number')value=String(value);
    return typeof value==='string' && value.length<=80 &&
        /^\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(value) && Number.isFinite(+value) ? value:null;
}
export function normalizePools(json) {
    if(!Array.isArray(json?.data))throw Error('Missing pools');
    const pools=new Map();
    for(const pool of json.data.slice(0,20)) {
        const a=pool?.attributes;
        const key=pool?.relationships?.base_token?.data?.id;
        if(!valid(a?.address)||typeof key!=='string'||!key.startsWith('solana_')||!valid(key.slice(7)))continue;
        const created=Date.parse(a.pool_created_at);
        pools.set(a.address,{mint:key.slice(7),pool:a.address,created:Number.isFinite(created)?created:null,
            priceUsd:decimal(a.base_token_price_usd),liquidityUsd:decimal(a.reserve_in_usd)});
    }
    return [...pools.values()];
}
export function samples(json,mints) {
    if(!Array.isArray(json))throw Error('Missing quotes');
    const out=new Map(mints.map(mint=>[mint,{mint,pool:null,priceUsd:null,liquidityUsd:null}]));
    for(const p of json) {
        const mint=p?.baseToken?.address;
        if(p?.chainId!=='solana'||!valid(p.pairAddress)||!out.has(mint))continue;
        const prev=out.get(mint),liquidityUsd=decimal(p.liquidity?.usd);
        if(prev.pool && Number(prev.liquidityUsd||0)>=Number(liquidityUsd||0))continue;
        out.set(mint,{mint,pool:p.pairAddress,priceUsd:decimal(p.priceUsd),liquidityUsd,
            volume5m:decimal(p.volume?.m5)});
    }
    return [...out.values()];
}
