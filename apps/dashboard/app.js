'use strict';
const $ = id => document.getElementById(id);
const snapshot = JSON.parse($('data').textContent);
const {report, study, scan, wasm} = snapshot;
const {strategies, policy, tape} = report;
const view = $('view');
const names = {overview:'Overview', markets:'Token analysis', paper:'Paper trading', tests:'Backtesting', research:'Research lab'};
if (scan) names.scanner = 'Scanner';
const headings = {overview:'Portfolio overview',paper:'Paper trading replay', scanner:'Solana pool scanner'};
let page = 'overview', timer, draw;
const selected = () => strategies[Number($('strategy').value)];
const escapeHtml = text => String(text ?? '—').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"','&quot;');
const num = n => Number(n).toLocaleString('en-US', {maximumFractionDigits:4});
const decimal = n => {
    const value = BigInt(n);
    const abs = value < 0n ? -value : value;
    return (abs / 100n).toLocaleString('en-US') + '.' + String(abs % 100n).padStart(2,'0');
};
const usd = n => (BigInt(n)<0n?'−':'') + '$' + decimal(n);
const delta = n => `<span class="${n>0?'up':n<0?'down':''}">${n>0?'+':''}${usd(n)}</span>`;
const percent = n => n == null ? '—' : (n * 100).toFixed(2) + '%';
const time = ms => num((ms - tape.ticks[0].received_ms) / 60000) + 'm';
const table = (heads,rows) => `<div class="scroll"><table><thead><tr>${heads.map(h=>`<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.map(cols=>`<tr>${cols.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
const stats = pairs => `<div class="stats">${pairs.map(([label,value])=>`<div><small>${label}</small><strong>${value}</strong></div>`).join('')}</div>`;
const options = choices => choices.map((name,i)=>`<option value="${i}">${escapeHtml(name)}</option>`).join('');
const ticks = tape.ticks;
const title = (name,tools='') => `<div class="row"><h2>${name}</h2>${tools}</div>`;

// Use event index to keep simultaneous observations individually visible.
function plot(series, format, labels, bars=false) {
    draw = () => {
        const area = $('chart');
        const w = area.clientWidth, h = area.clientHeight;
        const values = series.flat().filter(Number.isFinite);
        if (!values.length) {area.textContent='No observed prices in this window.'; return;}
        const min = Math.min(...values), max = Math.max(...values);
        const pad = (max-min || Math.abs(min) || 1)*0.12;
        const span = (max+pad-(bars ? 0 : min-pad))/4;
        const unit = 10 ** Math.floor(Math.log10(span));
        const spacing = ([1,1.25,1.5,2,2.5,3,4,5,6,8,10].find(v=>v*unit>=span)??10)*unit;
        const low = bars ? 0 : Math.floor((min-pad)/spacing)*spacing;
        const high = low+Math.max(4,Math.ceil((max+pad-low)/spacing))*spacing;
        const right = w-Math.min(w/3, Math.max(format(high).length,format(low).length)*7.5+14);
        const x = i=>6+(right-12)*i/Math.max(1,labels.length-1);
        const y = v=>10+(h-44)*(high-v)/(high-low);
        let svg = `<svg width="100%" height="100%" role="img" aria-label="${escapeHtml(area.getAttribute('aria-label'))}"><defs><linearGradient id="tint" x1="0" x2="0" y1="0" y2="1"><stop stop-color="#57d8d0" stop-opacity=".2"/><stop offset="1" stop-color="#57d8d0" stop-opacity=".01"/></linearGradient></defs>`;
        for(let i=0;i<=Math.round((high-low)/spacing);i++){
            const v=low+spacing*i;
            svg+=`<path d="M0 ${y(v)}H${right}" stroke="#303844" stroke-dasharray="3 4"/><text x="${right+7}" y="${y(v)+4}">${format(v)}</text>`;
        }
        const count = Math.min(labels.length,w<500?3:6);
        for (let j=0;j<count;j++){
            const i=Math.round((labels.length-1)*j/Math.max(1,count-1));
            svg+=`<text x="${x(i)}" y="${h-6}" text-anchor="${!j?'start':j===count-1?'end':'middle'}">${labels[i]}</text>`;
        }
        series.forEach((s,k)=>{
            const color = k?'#ba9aff':'#63e1dd';
            let path='';
            s.forEach((v,i)=>{
                if (v==null) return;
                if(bars) svg+=`<path d="M${x(i)} ${y(0)}V${y(v)}" stroke="${color}" stroke-width="${Math.max(1,Math.min(16,right/s.length*.65))}"/>`;
                else path+=(i && s[i-1]!=null?'L':'M')+x(i)+' '+y(v);
            });
            if (!bars) {
                if(!k && s.every(Number.isFinite))svg+=`<path d="${path}L${x(s.length-1)} ${h-34}H6Z" fill="url(#tint)"/>`;
                svg+=`<path d="${path}" fill="none" stroke="${color}" stroke-width="${k?1.8:2.5}" stroke-linejoin="round" stroke-dasharray="${k?'6 5':'none'}"/>`;
                s.forEach((v,i)=>{
                    if(v!=null && (s[i+1]==null || s[i-1]==null))svg+=`<circle cx="${x(i)}" cy="${y(v)}" r="3" fill="${color}"/>`;
                });
            }
        });
        const step=(right-12)/Math.max(1,labels.length-1);
        labels.forEach((label,i)=>{
            svg+=`<rect x="${Math.max(0,x(i)-step/2)}" width="${step}" height="${h-25}" fill="transparent"><title>${label} · ${series.map(s=>s[i]==null?'Missing':format(s[i])).join(' / ')}</title></rect>`;
        });
        area.innerHTML=svg+'</svg>';
    };
    draw();
}
window.addEventListener('resize',()=>draw?.());

function overview(r){
    const l=r.ledger, open=Object.entries(l.positions).filter(([,p])=>p.units_atoms!=='0');
    const holdings=open.map(([name,p])=>[
        `<span class="asset"><i aria-hidden="true">${name[0]}</i>${name}</span>`,decimal(p.units_atoms),usd(p.basis_minor),
        r.blocked_assets.includes(name)?'<span class="warning">Blocked</span>':'Quoted'
    ]);
    const results=strategies.map((a,i)=>[
        `<button class="link" data-strategy="${i}">${a.strategy}</button>`,usd(a.liquidation_minor),delta(a.net_minor),percent(a.max_drawdown_bps/10000),usd(a.ledger.fees_minor),a.blocked
    ]);
    const log=r.decisions.filter(d=>d.action!=='abstain'||d.reason==='unavailable depth or price');
    const seen=new Set();
    const changes=log.filter(d=>{
        const key=d.asset+d.reason;
        if(seen.has(key))return false;
        seen.add(key);return true;
    }).reverse().slice(0,6);
    view.innerHTML=stats([['Est. liquidation',usd(r.liquidation_minor)],['Net P&L',delta(r.net_minor)],['Cash',usd(l.cash_minor)],['Realized P&L',delta(r.realized_minor)],['Unrealized P&L',delta(r.unrealized_minor)],['Max drawdown',percent(r.max_drawdown_bps/10000)],['Fees paid',usd(l.fees_minor)]])+
    `<div class="grid"><section>${title('Portfolio value','<div class="legend"><span>Est. liquidation</span><span>Last mark</span></div>')}
    <div id="chart" aria-label="Estimated liquidation and last marked portfolio value in USD by event"></div></section>
    <section>${title('Open positions',`<small>${open.length} held</small>`)}
    ${open.length?table(['Asset','Units','Basis','Exit'],holdings):'<p>No assets held at this point in the simulation.</p>'}
    <p class="note">${r.blocked?`<span class="warning">${r.blocked_assets.join(', ')} · No full exit.</span> Blocked units stay in the portfolio at zero estimated proceeds.`:'Liquidation includes estimated exit costs. Last marks may be stale.'}</p></section>
    <section>${title('Strategy comparison',`<small>Initial capital ${usd(policy.capital_minor)}</small>`)}${table(['Strategy','Liquidation','Net P&L','Max DD','Fees','Blocked'],results)}</section>
    <section>${title('Decision log','<button class="link" id="journal">Full replay →</button>')}
    ${changes.length?table(['Time','Asset','First action or constraint'],changes.map(d=>[time(d.ms),d.asset,d.action==='abstain'?'No depth or price':d.action+' · '+d.reason])):'<p>No order requests or blocked quotes.</p>'}</section></div>`;
    view.querySelectorAll('[data-strategy]').forEach((btn,i)=>{
        if(strategies[i]===r)btn.closest('tr').className='selected';
        btn.onclick=()=>{$('strategy').value=i;render();view.querySelectorAll('[data-strategy]')[i].focus({preventScroll:true});};
    });
    $('journal').onclick=()=>go('paper');
    plot([r.equity.map(e=>Number(e.minor)/100),r.equity.map(e=>Number(e.marked_minor)/100)],v=>'$'+v.toLocaleString('en-US',{maximumFractionDigits:2}),r.equity.map(e=>time(e.ms)));
}

function markets(r){
    const assets=[...new Set(ticks.map(t=>t.asset))];
    view.innerHTML=`<section>${title('Market observations',`<div class="controls"><select id="asset" aria-label="Asset">${options(assets)}</select><select id="field" aria-label="Measurement">${options(['Price in USD','Volume in USD','Depth in tokens'])}</select></div>`)}
    <div id="chart" aria-label="Synthetic market series by event"></div></section><section class="wide"><h2>Feature history</h2><div id="features"></div></section>`;
    const update=()=>{
        const series=ticks.map((t,i)=>({...t,f:r.decisions[i].features})).filter(t=>t.asset===assets[Number($('asset').value)]);
        const index=Number($('field').value);
        const price=t=>t.price_micros==null?null:t.price_micros/1e6;
        const depth=t=>t.depth_atoms==null?null:t.depth_atoms/100;
        plot([series.map(t=>[price(t),t.volume_usd,depth(t)][index])],v=>index?num(v):'$'+v.toFixed(6),series.map(t=>time(t.received_ms)),index!==0);
        $('features').innerHTML=table(['Elapsed','Price USD','Volume USD','Depth','ROC 3m','Relative volume','Volatility','Market'],series.reverse().map(t=>[
            time(t.received_ms),price(t)?.toFixed(6)??'—',t.volume_usd==null?'—':num(t.volume_usd),depth(t)==null?'—':num(depth(t)),
            t.f.roc_bps==null?'—':percent(t.f.roc_bps/10000),t.f.relative_volume?.toFixed(2)??'—',percent(t.f.volatility),t.closed?'Closed':price(t)==null?'Gap':'Quoted'
        ]));
    };
    $('asset').onchange=$('field').onchange=update;
    update();
}

function paper(r){
    const rows=r.ledger.journal;
    view.innerHTML=`<section>${title('Virtual execution journal',`<div class="controls"><button id="restart">Restart</button><button id="play">Play</button><button id="step">Step</button></div>`)}
    <input type="range" id="cursor" min="0" max="${rows.length-1}" value="0" aria-label="Journal event">
    <div id="event"></div><div id="log"></div>
    <p>Playback only. The saved paper checkpoint stays unchanged.</p></section>`;
    const cursor=$('cursor');
    function pause(){clearInterval(timer);timer=null;$('play').textContent='Play';}
    function update(){
        const i=Number(cursor.value), row=rows[i];
        $('step').disabled=$('play').disabled=i===rows.length-1;
        if($('play').disabled)pause();
        const d=r.decisions.find(d=>d.asof_seq===row.seq||d.asof_seq+1===row.seq&&d.action!=='abstain');
        $('event').innerHTML=stats([['Event',(i+1)+' / '+rows.length],['Cash',usd(row.cash_minor)],['Reserved',usd(row.reserved_minor)],['Fee',usd(row.fee_minor)]])+
            `<p>${d?escapeHtml(d.asset+' · '+d.action+' · '+d.reason):'Opening balance'}</p>`;
        $('log').innerHTML=table(['Event','Asset','State','Reason','Filled atoms','Cash','Reserved'],rows.slice(Math.max(0,i-15),i+1).reverse().map(e=>
            [e.seq,e.asset||'—',e.state,e.reason??'—',e.filled_atoms,usd(e.cash_minor),usd(e.reserved_minor)]));
    }
    cursor.oninput=update;
    $('restart').onclick=()=>{pause();cursor.value=0;update();};
    $('step').onclick=()=>{cursor.stepUp();update();};
    $('play').onclick=()=>{
        if(timer)return pause();
        $('play').textContent='Pause';
        timer=setInterval(()=>$('step').click(),300);
    };
    update();
}

function tests(){
    const scenarios=[...study.exits,study.zero_cost];
    view.innerHTML=`<section>${title('Paired exit comparison',`<select id="exit" aria-label="Exit policy">${options([...study.exits.map(s=>s.policy.exit),'Zero costs · '+policy.exit])}</select>`)}
    <div id="costs"></div><div id="comparison"></div><p>Each row replays the same observations in a separate portfolio. Liquidation deducts estimated exit costs. Blocked units stay held.</p></section>`;
    view.insertAdjacentHTML('beforeend',`<section class="wide"><h2>Dependence on one asset</h2>
    ${table(['Strategy','Base policy P&L','Best positive asset','Net without it'], strategies.map(s=>[s.strategy,delta(s.net_minor),s.fragility.best_asset??'—',delta(s.fragility.without_best_minor)]))}
    <p>Original ${policy.exit} policy. Subtract the largest positive contribution with other fills held fixed. This does not reallocate the budget.</p></section>`);
    $('exit').value=study.exits.findIndex(s=>s.policy.exit===policy.exit);
    $('exit').onchange=()=>{
        const s=scenarios[Number($('exit').value)],p=s.policy;
        $('costs').innerHTML=stats([['Capital',usd(p.capital_minor)],['Fee',p.fee_bps+' bp'],['Fixed cost',usd(p.fixed_minor)],['Slippage',p.slippage_bps+' bp'],['Latency',p.latency_ms+' ms'],['Horizon',p.exit==='hold'?'Open':p.horizon_steps+'m']]);
        $('comparison').innerHTML=table(['Strategy','Net P&L','Peak drawdown','Paid fees','Blocked'],s.strategies.map(a=>[a.strategy,delta(a.net_minor),percent(a.max_drawdown_bps/10000),usd(a.fees_minor),a.blocked]));
    };
    $('exit').onchange();
}

let bindings;
function lab(){
    view.innerHTML=`<section>${title('Price thresholds',`<small>${study.population} assets · ${policy.horizon_steps} min horizon</small>`)}
    <p>The signal requires a 10% rise over the first three minutes. A hit uses any quoted price in the following window. The measurement excludes missing windows and retains observed closures.</p>
    ${table(['Multiple','Evaluated','Hits','Rate','Wilson 95%','False positives','False negatives','Precision','Recall'],study.thresholds.map(t=>[t.multiple+'×',t.evaluated,t.hits,percent(t.base_rate),t.wilson_95?.map(percent).join(' – ')??'—',t.fp,t.fn,percent(t.precision),percent(t.recall)]))}
    <p class="warning">Synthetic sample. ${escapeHtml(study.inference)}. Price hits do not establish executable returns.</p></section>
    <section class="wide"><h2>Retrospective excursions</h2>${table(['Asset','Signal','Best move','Worst move','First 2×','End state'],study.assets.map(a=>[a.asset,a.signal==null?'—':a.signal?'Yes':'No',a.mfe_bps==null?'—':percent(a.mfe_bps/10000),a.mae_bps==null?'—':percent(a.mae_bps/10000),a.first_hit_ms?.[0]==null?'—':a.first_hit_ms[0]/60000+'m',a.status]))}</section>`;
    if(!wasm)return;
    view.insertAdjacentHTML('beforeend',`<section class="wide">${title('WebAssembly replay',`<div class="controls"><select id="fixture" aria-label="Fixture">${options(['FX-01','FX-02','FX-03','FX-04','FX-05'])}</select><label id="fee">Fee (¢) <input type="number" id="charge" min="0" max="15" value="1"></label><button id="run">Run fixture</button></div>`)}
    <label>Or load a local synthetic scenario up to 1 MiB <input id="import" type="file" accept=".json,.jsonl"></label>
    <select id="format" aria-label="Imported format"><option>Fixed JSON</option><option>Fixed JSONL</option><option>Market JSONL</option></select>
    <pre id="result" aria-live="polite"></pre></section>`);
    $('fixture').onchange=$('import').onchange=()=>{
        const local=!!$('import').files.length;
        $('fixture').disabled=local;
        $('fee').hidden=local||Number($('fixture').value)>1;
        $('run').textContent=local?'Run file':'Run fixture';
        $('result').textContent='';
    };
    $('run').onclick=async()=>{
        const result=$('result'),i=Number($('fixture').value),fee=$('charge').valueAsNumber;
        try{
            let text=wasm.cases[i];
            const file=$('import').files[0],format=$('format').selectedIndex;
            if(file && file.size>1048576)throw new Error('Maximum file size is 1 MiB.');
            if(!file && i<2){
                if(!Number.isInteger(fee)||fee<0||fee>15)throw new Error('Use whole cents from 0 to 15.');
                const data=JSON.parse(text);
                for(const e of data.events)if('fee_minor' in e)e.fee_minor=String(fee);
                text=JSON.stringify(data);
            }
            bindings??=import('data:text/javascript;base64,'+wasm.module).then(async m=>{
                await m.default({module_or_path:Uint8Array.from(atob(wasm.bytes),c=>c.charCodeAt(0))});
                return m;
            });
            const api=await bindings,bytes=file?new Uint8Array(await file.arrayBuffer()):new TextEncoder().encode(text);
            const record=JSON.parse((file?format===2:i>=2)?api.replayMarket(bytes):api.replay(bytes,!!file&&format===1));
            result.textContent=JSON.stringify(record,null,2);
        }catch(e){result.textContent='Replay failed. '+e.message;}
    };
}

function scanner(){
    const items=scan.samples;
    view.innerHTML=`<section>${title('Saved pools',`<div class="controls"><input type="search" id="search" placeholder="Search by mint or symbol" aria-label="Search by mint or symbol"><select id="sort" aria-label="Sort pools">${options(['Liquidity ↓','5m volume ↓','Newest pool'])}</select></div>`)}
    <div id="pools"></div><p>Evidence flags are experimental. A blank value means unavailable. Source time and executable depth are unknown.</p></section>`;
    const update=()=>{
        const q=$('search').value.trim(),key=['liquidity_usd','volume_5m_usd','created_ms'][Number($('sort').value)];
        const rows=items.filter(s=>s.mint.includes(q) || s.symbol?.toLowerCase().includes(q.toLowerCase())).sort((a,b)=>(b[key]??-1)-(a[key]??-1));
        $('pools').innerHTML=rows.length?table(['Token / mint','DEX','Price USD','Liquidity USD','Vol. 5m USD','Risk evidence'],rows.map(s=>[
            `<details><summary>${escapeHtml(s.symbol)} · ${escapeHtml(s.mint.slice(0,7))}…</summary><pre>${escapeHtml(JSON.stringify(s,null,2))}</pre></details>`,
            escapeHtml(s.dex),escapeHtml(s.price_usd),s.liquidity_usd==null?'—':num(s.liquidity_usd),s.volume_5m_usd==null?'—':num(s.volume_5m_usd),escapeHtml(s.risk.flags.join(', ')||'UNKNOWN')])):'<p>No saved pools match this search.</p>';
    };
    $('sort').onchange=$('search').oninput=update;
    update();
}

function go(id){page=id;render();}
function render(){
    clearInterval(timer);timer=null;draw=null;
    document.querySelectorAll('nav button').forEach(b=>{
        if(b.dataset.page===page)b.setAttribute('aria-current','page');
        else b.removeAttribute('aria-current');
    });
    document.querySelector('h1').textContent=headings[page]||names[page];
    $('strategy').hidden=!['overview','markets','paper'].includes(page);
    $('source').textContent=page==='scanner'?
        'DEX Screener · Solana · Saved '+new Date(scan.samples[0].received_ms).toISOString()+' · Read only':
        'Synthetic markets · '+ticks.length+' observations · '+time(ticks.at(-1).received_ms)+' elapsed · USD'+(snapshot.name?' · Paper '+snapshot.name+' · '+snapshot.state:'');
    ({overview,markets,paper,tests,research:lab,scanner})[page](selected());
}
for (const [id,label] of Object.entries(names)){
    const button=document.createElement('button');
    button.dataset.page=id;button.textContent=label;button.onclick=()=>go(id);
    document.querySelector('nav').append(button);
}
$('strategy').innerHTML=options(strategies.map(s=>s.strategy));
$('strategy').value=1;
$('strategy').onchange=render;
$('version').textContent=report.engine;
$('export').onclick=()=>{
    const data=page==='scanner'?scan:['tests','research'].includes(page)?study:report;
    const link=document.createElement('a');
    link.download='quantforge-'+page+'.json';
    link.href=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:'application/json'}));
    link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
};
render();
