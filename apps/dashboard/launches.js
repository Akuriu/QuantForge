// Shared between the portable terminal and the single cloud collector.
// No wallet, subscriptions to metered feeds or token metadata fetches.
globalThis.QFLaunches = (() => {
    const valid = value => typeof value === 'string' && /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(value);
    function parse(raw, now) {
        if(typeof raw !== 'string' || raw.length > 32768)return;
        let msg;
        try {msg=JSON.parse(raw);} catch {return;}
        if(!valid(msg?.mint) || !['create','migrate','migration'].includes(msg.txType))return;
        if(typeof msg.signature!=='string' || !/^[1-9A-HJ-NP-Za-km-z]{64,90}$/.test(msg.signature))return;
        const symbol=typeof msg.symbol==='string'?msg.symbol.replace(/[^\x20-\x7e]/g,'').trim().slice(0,20):'';
        return {kind:msg.txType==='create'?'create':'migration',mint:msg.mint,
            signature:msg.signature,symbol,received:now,
            capSol:Number.isFinite(msg.marketCapSol) && msg.marketCapSol>=0 ? msg.marketCapSol:null};
    }
    function subscribe(socket) {
        for(const method of ['subscribeNewToken','subscribeMigration'])socket.send(JSON.stringify({method}));
    }
    const key=e=>e.mint+':'+e.kind+':'+e.signature;
    return {parse,subscribe,valid,key,url:'wss://pumpportal.fun/api/data'};
})();
