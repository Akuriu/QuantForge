'use strict';
// Fictional markets, deterministic for a fixed snapshot anchor.
// This script is included only by the offline demo builder.
globalThis.QFSample = (() => {
    const ids='ABCDEFG'.split('').map(c=>c.repeat(43));
    const mints='HJKLMNP'.split('').map(c=>c.repeat(43));
    const quote='Q'.repeat(43), symbols=['DEMO-A','DEMO-B','DEMO-C','DEMO-D','DEMO-E','DEMO-F','DEMO-G'];
    const anchor=Math.floor(Date.now()/86400000)*86400;
    const series=(i,step)=>{
        const rows=[];
        const end=Math.floor(anchor/step)*step;
        for(let j=0;j<120;j++){
            const mid=k=>.0001*(i+1)*(1+.003*k+.13*Math.sin(k/8+i)+.035*Math.sin(k*1.7));
            const o=mid(j),c=mid(j+1), h=Math.max(o,c)*1.012,l=Math.min(o,c)*.988;
            rows.push([end-(120-j)*step,o,h,l,c,1000+700*(1+Math.sin(j*.57+i))]);
        }
        return rows;
    };
    const stats={buys:230,sells:184};
    const activity=Object.fromEntries(['m5','h1','h6','h24'].map((k,i)=>[k,{buys:stats.buys*(i+1),sells:stats.sells*(i+1)}]));
    const moves=i=>({m5:.2-i*.1,h1:2-i,h6:5-i*2,h24:10-i*3});
    const pair=i=>({chainId:'solana',pairAddress:ids[i],baseToken:{address:mints[i],symbol:symbols[i]},quoteToken:{address:quote,symbol:'USD'},dexId:'sample',priceUsd:series(i,300).at(-1)[4],marketCap:100000*(i+1),liquidity:{usd:20000*(i+1)},volume:{h24:45000*(i+1)},txns:activity,priceChange:moves(i),pairCreatedAt:(anchor-86400*(i+1))*1000});
    const gecko=i=>({attributes:{address:ids[i],name:symbols[i]+' / USD',base_token_price_usd:pair(i).priceUsd,market_cap_usd:pair(i).marketCap,reserve_in_usd:pair(i).liquidity.usd,volume_usd:{h24:pair(i).volume.h24},price_change_percentage:moves(i),transactions:activity,pool_created_at:new Date(pair(i).pairCreatedAt).toISOString()},relationships:{base_token:{data:{id:'solana_'+mints[i]}},quote_token:{data:{id:'solana_'+quote}},dex:{data:{id:'sample'}}}});
    function request(raw) {
        const url=new URL(raw),path=url.pathname, q=url.searchParams;
        const all=ids.map((_,i)=>i);
        const search=q.get('q')||q.get('query');
        const found=search?all.filter(i=>[symbols[i],ids[i],mints[i]].some(x=>x.toLowerCase().includes(search.toLowerCase()))):all;
        if(path.includes('/ohlcv/')){
            const i=ids.indexOf(path.split('/pools/')[1].split('/')[0]);
            if(i<0)throw Error('Unknown fictional pool');
            const unit=path.split('/').at(-1), step=({minute:60,hour:3600,day:86400})[unit]*Number(q.get('aggregate')||1);
            return {meta:{base:{address:mints[i]}},data:{attributes:{ohlcv_list:series(i,step).reverse()}}};
        }
        if(path.endsWith('/trades')){
            const i=ids.indexOf(path.split('/pools/')[1].split('/')[0]), p=pair(i);
            return {data:Array.from({length:96},(_,j)=>{
                const buy=j%3!==0,total=20+((j*37)%140);
                return {attributes:{block_timestamp:new Date((anchor-j*17)*1000).toISOString(),to_token_address:buy?mints[i]:quote,from_token_address:buy?quote:mints[i],price_to_in_usd:p.priceUsd,price_from_in_usd:p.priceUsd,to_token_amount:total/p.priceUsd,from_token_amount:total/p.priceUsd,volume_in_usd:total}};
            })};
        }
        if(url.hostname==='api.dexscreener.com')return {pairs:found.filter(i=>search||path.split('/').at(-1).split(',').includes(ids[i])).map(pair)};
        return {data:Number(q.get('page')||1)>1?[]:found.map(gecko)};
    }
    const launches=ids.slice(0,4).map((_,i)=>({mint:mints[i],symbol:symbols[i],kind:i%2?'migration':'create',signature:'R'.repeat(64)+i,received:(anchor-i*60)*1000}));
    return {ids,request,launches};
})();
