'use strict';
// In a portable file, open one direct socket while the tab is visible.
// In cloud mode always use the authenticated relay, even after failures.
(() => {
    const cloud=document.documentElement.dataset.feed==='cloud';
    const feed=globalThis.QFLaunches;
    const events=new Map();
    const dialog=byId('stream'), indicator=byId('launchpad');
    let socket, timer, failures=0, last=0, state='Connecting', stored=0;
    function statusText() {
        const receiving=last && Date.now()-last<90000 && state==='Receiving';
        indicator.classList.toggle('receiving',Boolean(receiving));
        const source=sample?'Fictional snapshot':cloud?'Cloud relay':'This tab only';
        indicator.title=source+' · '+state;
        byId('launchStatus').textContent=(sample?'Synthetic · ':'Pump.fun · ')+state+' · Receipt UTC';
        byId('feedStatus').textContent=source+' · '+state+
            (last?' · Last receipt '+utc(last)+' UTC':' · No events yet')+
            (stored?' · Stored '+utc(stored)+' UTC':'');
    }
    function render() {
        if(dialog.open)renderRows(byId('launchRows'));
        if(!byId('livePanel').hidden)renderRows(byId('inlineLaunches'));
    }
    function renderRows(rows) {
        const list=document.createDocumentFragment();
        for(const item of [...events.values()].reverse()) {
            const row=node('button'), desc=node('span'), tag=node('span',item.kind==='create'?'New token':'Migration');
            desc.append(node('b',item.symbol||short(item.mint)),node('small',short(item.mint)));
            tag.append(node('small',utc(item.received)+' UTC'));
            row.append(desc,tag);row.title=item.mint;
            row.onclick=()=>{dialog.close();openPicker('Search Solana',item.mint);};
            list.append(row);
        }
        rows.replaceChildren(list);
    }
    function remember(e) {
        if(!feed.valid(e?.mint) || !Number.isSafeInteger(e.received))return;
        const id=feed.key(e);
        if(events.has(id))return;
        events.set(id,e);last=Math.max(last,e.received);
        if(events.size>100)events.delete(events.keys().next().value);
    }
    function stop() {
        clearTimeout(timer);
        const ws=socket;socket=null;
        if(ws)ws.close();
        state='Paused';statusText();
    }
    function connect() {
        if(sample || socket || !auto || document.hidden)return;
        state='Connecting';statusText();
        if(cloud) {
            const source=socket=new EventSource('/events');
            source.onmessage=({data})=>{
                if(source!==socket)return;
                const msg=JSON.parse(data);
                if(msg.recent)for(const e of [...msg.recent].reverse())remember(e);
                if(msg.health) {
                    state=msg.health.state==='receiving'?'Receiving':msg.health.state;
                    stored=msg.health.saved;
                }
                if(msg.event){remember(msg.event);state='Receiving';}
                statusText();if(msg.event||msg.recent)render();
            };
            source.onerror=()=>{
                if(source!==socket)return;
                state='Relay unavailable';statusText();
                if(source.readyState===EventSource.CLOSED){socket=null;timer=setTimeout(connect,15000);}
            };
            return;
        }
        const ws=socket=new WebSocket(feed.url);
        ws.onopen=()=>{if(ws===socket){feed.subscribe(ws);state='Waiting for launches';statusText();}};
        ws.onmessage=({data})=>{
            if(ws!==socket)return;
            const event=feed.parse(data,Date.now());
            if(!event)return;
            failures=0;state='Receiving';remember(event);statusText();render();
        };
        ws.onclose=()=>{
            if(socket!==ws)return;
            socket=null;state='Disconnected · retrying';statusText();
            timer=setTimeout(connect,Math.min(60000,2000*2**Math.min(5,failures++)));
        };
    }
    byId('marketTabs').addEventListener('click',render);
    byId('cloudInfo').hidden=!cloud;
    indicator.onclick=()=>{dialog.showModal();statusText();render();};
    byId('hideStream').onclick=()=>dialog.close();
    const sync=()=>auto && !document.hidden ? connect() : stop();
    document.addEventListener('visibilitychange',sync);
    byId('auto').addEventListener('click',sync);
    window.addEventListener('pagehide',stop);
    window.addEventListener('pageshow',sync);
    setInterval(statusText,15000);
    if(sample){
        state='Synthetic snapshot';for(const event of sample.launches)remember(event);statusText();
    }else sync();
})();
