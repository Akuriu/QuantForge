'use strict';
// Each row is [Unix seconds, open, high, low, close, USD volume]. Missing
// intervals stay missing. A gap breaks lines and gets a vertical marker.
function parseCandles(payload, mint, seconds) {
    if (payload?.meta?.base?.address !== mint) throw Error('Pool orientation mismatch');
    const rows = payload?.data?.attributes?.ohlcv_list;
    if (!Array.isArray(rows) || rows.length > 200) throw Error('Invalid OHLCV response');
    const unique = new Map();
    for (const row of rows) {
        if (!Array.isArray(row) || row.length !== 6 || !row.every(Number.isFinite)) continue;
        const [t,o,h,l,c,v] = row;
        if (!Number.isSafeInteger(t) || t < 0 || t % seconds || t > Date.now()/1000 + 60 ||
            l <= 0 || l > Math.min(o,c) || h < Math.max(o,c) || v < 0) continue;
        unique.set(t,row);
    }
    return Array.from(unique.values()).sort((a,b)=>a[0]-b[0]);
}

// A gap starts a new indicator history. Live values can include the forming
// candle. Crossings only include bars that ended before the data was read.
function studies(rows, interval, asOf) {
    const ema=[], rsi=[], crossings=[];
    let sum=0, count=0, avg, gain=0, loss=0;
    rows.forEach(([t,,,,close],i)=>{
        if(i && t-rows[i-1][0]!==interval)count=sum=gain=loss=0;
        if(++count<=20) {sum+=close;avg=sum/count;}
        else avg+=(close-avg)*2/21;
        ema.push(count>=20?avg:null);
        if(count>1) {
            const diff=close-rows[i-1][4];
            gain=(count>15?gain*13/14:gain)+Math.max(diff,0)/14;
            loss=(count>15?loss*13/14:loss)+Math.max(-diff,0)/14;
        }
        rsi.push(count<15?null:gain+loss===0?50:100*gain/(gain+loss));
        if(count<=20 || t+interval>asOf)return;
        const prior=rows[i-1][4]-ema[i-1];
        if((prior<=0 && close>avg) || (prior>=0 && close<avg))
            crossings.push({time:t+interval, up:close>avg, close, avg, rsi:rsi[i], index:i});
    });
    return {ema,rsi,crossings};
}

function mountChart(price, compact, utc) {
    const el = id => document.getElementById(id);
    const canvas = el('chart'), ctx = canvas.getContext('2d');
    const green = '#28d9b2', pink = '#ff637f', purple = '#b49aff', amber = '#fabc69';
    let rsi=true, profile=true, events=false, measuring=false, selection=null;
    let values=studies([],0,0), nearest;
    const hint = el('chartHint');
    let rows = [], interval, cursor, drag, frame, step;
    let limit, back, follow = true, line = false, volume = true, ema = true;
    const clamp = (x,min,max) => Math.min(max,Math.max(min,x));
    function queue() {
        if (!frame) frame = requestAnimationFrame(paint);
    }
    function reset() {
        limit = canvas.clientWidth < 600 ? 48 : 104;
        back = 0;
        cursor = drag = selection = null;
        follow = true;
        queue();
    }
    function update(data, seconds, fresh, asOf=Date.now()/1000) {
        const anchor = rows[rows.length-1-back]?.[0];
        rows = data;
        interval = seconds;
        values=studies(rows,interval,asOf);
        el('signalNote').textContent=rows.length
            ? values.crossings.length+' EMA crossings · Closed bars'
            : 'Waiting for candles';
        if (fresh || !limit) reset();
        else if (!follow) {
            const index = rows.findLastIndex(r=>r[0]<=anchor);
            back = index < 0 ? Math.max(0,rows.length-limit) : rows.length-index-1;
        }
        queue();
    }
    function paint() {
        frame = null;
        const width = canvas.clientWidth, height = canvas.clientHeight;
        if (!width || !height) return;
        const scale = Math.min(3,window.devicePixelRatio || 1);
        canvas.width = Math.round(width*scale);
        canvas.height = Math.round(height*scale);
        ctx.scale(scale,scale);
        if (!rows.length) { el('legend').replaceChildren();hint.textContent='';return; }
        ctx.font = '11px ui-monospace, monospace';
        ctx.textBaseline = 'middle';
        const segment = (x,y,x2,y2,color,dash=[])=>{
            ctx.strokeStyle=color;ctx.setLineDash(dash);ctx.beginPath();
            ctx.moveTo(x,y);ctx.lineTo(x2,y2);ctx.stroke();ctx.setLineDash([]);
        };
        const label = (txt,x,y,color='#8795ac',align='left')=>{
            ctx.fillStyle=color;ctx.textAlign=align;ctx.fillText(txt,x,y);
        };
        const mobile=width<600, axis=width-(mobile?82:92), left=8, bottom=height-25;
        if(mobile)ctx.font='10px ui-monospace, monospace';
        const rsiTop=rsi?bottom-clamp(Math.round(height*.205),52,112):bottom;
        const base=volume?rsiTop-Math.round(height*.135):rsiTop;
        const padRight=profile?Math.round(axis*(mobile?.105:.135)):0;
        const end=axis-padRight;
        hint.textContent=measuring?'Drag between two closes':events?'EMA crossings · Closed bars':
            profile?'Volume by close · USD':'Prices in USD';
        const count = Math.min(limit,rows.length);
        back = clamp(back,0,rows.length-count);
        const first = rows.length-back-count;
        const visible = rows.slice(first,first+count);
        const av=values.ema.slice(first,first+count), strengths=values.rsi.slice(first,first+count);
        step = Math.max(.1,(end-left-10)/count);
        nearest=px=>visible[clamp(Math.floor((px-left)/step),0,count-1)][0];
        const x = i=>left+(i+.5)*step;
        const extremes = visible.flatMap(r=>[r[2],r[3]]);
        if (ema) extremes.push(...av.filter(Number.isFinite));
        const hi = Math.max(...extremes), lo = Math.min(...extremes);
        const pad = (hi-lo)*.09 || hi*.01;
        const y = n=>8+(hi+pad-n)/(hi-lo+2*pad)*(base-16);
        const grids = Math.max(2,Math.floor(base/52));
        for (let i=0; i<=grids; i++) {
            const p = lo+(hi-lo)*i/grids;
            if (hi===lo && i) break;
            segment(0,y(p),axis,y(p),'#202633');
            if (Math.abs(y(p)-y(visible.at(-1)[4]))>17)label(price(p),axis+7,y(p));
        }
        const tick = Math.max(1,Math.ceil((interval>=3600?90:mobile?61:92)/step));
        const date = t=>{
            const iso=new Date(t*1000).toISOString();
            if(interval>=86400)return iso.slice(5,10);
            return interval>=3600 ? iso.slice(5,10)+' '+iso.slice(11,13)+'h' : utc(t*1000).slice(0,5);
        };
        for (let i=Math.floor(tick/2); i<count; i+=tick) {
            const bound=interval>=3600?33:19;
            if(x(i)<bound || x(i)>axis-bound)continue;
            segment(x(i),0,x(i),bottom,'#1c222f');
            label(date(visible[i][0]),x(i),height-12,undefined,'center');
        }
        label('UTC',axis+7,height-12);
        const ry=v=>rsiTop+10+(100-v)*(bottom-rsiTop-14)/100;
        if(rsi) {
            segment(0,rsiTop,axis,rsiTop,'#2a3041');
            ctx.fillStyle='#a18aff0e';
            ctx.fillRect(0,ry(70),axis,ry(30)-ry(70));
            for(const level of [30,70]) {
                segment(0,ry(level),axis,ry(level),'#a18aff44',[4,5]);
                label(String(level),axis+8,ry(level));
            }
        }
        if(profile) {
            // Sum each bar once, in the bin containing its close. These
            // are not individual trade prices, resting orders or depth.
            const bins=Array.from({length:clamp(Math.floor(base/6),10,70)},()=>[0,0]);
            for(const [,o,,,close,v] of visible) {
                const b=hi===lo?0:Math.min(bins.length-1,Math.floor((close-lo)*bins.length/(hi-lo)));
                bins[b][close>=o?0:1]+=v;
            }
            const max=Math.max(...bins.map(([up,down])=>up+down))||1;
            const size=hi===lo?5:(y(lo)-y(hi))/bins.length;
            bins.forEach(([up,down],i)=>{
                let edge=axis-4;
                for(const [amount,color] of [[up,green],[down,pink]]) {
                    const len=(padRight-6)*amount/max;
                    ctx.fillStyle=color+'9c';
                    ctx.fillRect(edge,y(lo)-i*size,-len,1-size);
                    edge-=len;
                }
            });
        }
        const maxVol = Math.max(...visible.map(r=>r[5])) || 1;
        const bar = Math.max(1,Math.min(18,Math.floor(step*.74)));
        visible.forEach(([t,o,h,l,c,v],i)=>{
            const center=x(i), col=c>=o?green:pink;
            const gap=i && t-visible[i-1][0]!==interval;
            if(gap) segment(center-step/2,0,center-step/2,bottom,'#a08451',[3,5]);
            if(rsi && i && !gap && strengths[i]!==null && strengths[i-1]!==null) {
                ctx.lineWidth=1.5;
                segment(x(i-1),ry(strengths[i-1]),center,ry(strengths[i]),purple);
                ctx.lineWidth=1;
            }
            if(volume) {
                ctx.fillStyle=col+'93';
                ctx.fillRect(center-bar/2,rsiTop-3,bar,-(rsiTop-base-6)*v/maxVol);
            }
            if(line) {
                if(i && !gap) {
                    ctx.lineWidth=1.6;
                    segment(x(i-1),y(visible[i-1][4]),center,y(c),'#50dfca');
                    ctx.lineWidth=1;
                } else {ctx.fillStyle=col;ctx.fillRect(center-1,y(c)-1,3,3);}
            } else {
                segment(center,y(h),center,y(l),col);
                ctx.fillStyle=col;ctx.fillRect(center-bar/2,Math.min(y(o),y(c)),bar,Math.max(1,Math.abs(y(c)-y(o))));
            }
            if(ema && i && !gap && av[i]!==null && av[i-1]!==null)
                segment(x(i-1),y(av[i-1]),center,y(av[i]),amber);
        });
        if(events)for(const e of values.crossings) {
            const i=e.index-first;
            if(i<0 || i>=count)continue;
            const tip=y(visible[i][e.up?3:2])+(e.up?4:-4);
            ctx.fillStyle=e.up?green:pink;
            ctx.beginPath();ctx.moveTo(x(i),tip);
            for(const dx of [-4,4])ctx.lineTo(x(i)+dx,tip+(e.up?7:-7));
            ctx.fill();
        }
        if(selection) {
            const [a,b]=selection.map(t=>visible.findIndex(r=>r[0]===t));
            if(a>=0 && b>=0) {
                const ca=visible[a][4], cb=visible[b][4], color=cb>=ca?green:pink;
                ctx.fillStyle=color+'22';ctx.fillRect(x(a),y(ca),x(b)-x(a),y(cb)-y(ca));
                segment(x(a),y(ca),x(b),y(cb),color);
                hint.textContent=(cb>=ca?'+':'')+(100*(cb/ca-1)).toFixed(2)+'% · '+Math.abs(selection[0]-selection[1])/60+' min';
            }
        }
        const last=visible.at(-1), mark=last[4]>=last[1]?green:pink;
        segment(0,y(last[4]),axis,y(last[4]),mark+'ac',[3,4]);
        ctx.fillStyle=mark;ctx.fillRect(axis,y(last[4])-10,width-axis,20);
        label(price(last[4]),axis+7,y(last[4]),'#061115');
        let index = count-1;
        if(cursor && (!drag || measuring) && cursor.x<=end) {
            index = clamp(Math.floor((cursor.x-left)/step),0,count-1);
            segment(x(index),0,x(index),bottom,'#9ba6bd',[3,4]);
            if(cursor.y>=0)segment(0,cursor.y,axis,cursor.y,'#9ba6bd',[3,4]);
            const pos=clamp(x(index),66,axis-66);
            ctx.fillStyle='#374159';ctx.fillRect(pos-62,bottom,124,23);
            label(new Date(visible[index][0]*1000).toISOString().slice(0,16).replace('T',' '),pos,bottom+12,'white','center');
        }
        if(rsi) {
            const value=strengths[index];
            label('RSI 14',9,rsiTop+10,purple);
            label(value===null?'—':value.toFixed(2),57,rsiTop+10,'#e1d9ff');
        }
        const [,o,h,l,c,v]=visible[index];
        const fields=[['O',price(o)],['H',price(h)],['L',price(l)],['C',price(c)]];
        if(volume) fields.push(['Vol',compact(v)]);
        const nodes=fields.map(([name,value])=>{
            const span=document.createElement('span'), b=document.createElement('b');
            b.style.color=c>=o?green:pink;b.textContent=value;
            span.append(name+' ',b);return span;
        });
        if(ema) {
            const item=document.createElement('em');
            item.textContent='EMA '+(av[index]===null?'—':price(av[index]));nodes.push(item);
        }
        el('legend').replaceChildren(...nodes);
    }
    function zoom(factor) {
        if(!rows.length) return;
        limit=clamp(Math.round(Math.min(rows.length,limit)*factor),12,Math.max(12,rows.length));
        queue();
    }
    canvas.onwheel=e=>{e.preventDefault();zoom(e.deltaY < 0 ? .8 : 1.25);};
    canvas.onpointerdown=e=>{
        if(!rows.length || !step)return;
        canvas.setPointerCapture(e.pointerId);drag={x:e.clientX,back};
        if(measuring) {
            const t=nearest(e.clientX-canvas.getBoundingClientRect().left);
            selection=[t,t];queue();
        }
    };
    canvas.onpointermove=e=>{
        const box=canvas.getBoundingClientRect();
        cursor={x:e.clientX-box.left,y:e.clientY-box.top};
        if(drag && measuring && selection)selection[1]=nearest(cursor.x);
        else if(drag) {
            back=clamp(drag.back+Math.round((e.clientX-drag.x)/step),0,Math.max(0,rows.length-limit));
            follow=!back;
        }
        queue();
    };
    canvas.onlostpointercapture=()=>{drag=null;queue();};
    canvas.onpointerleave=()=>{cursor=null;queue();};
    canvas.ondblclick=reset;
    el('zoomIn').onclick=()=>zoom(.8);el('zoomOut').onclick=()=>zoom(1.25);
    el('reset').onclick=reset;
    const press=(id,on)=>el(id).setAttribute('aria-pressed',String(on));
    el('line').onclick=el('candles').onclick=e=>{
        line=e.currentTarget.id==='line';press('line',line);press('candles',!line);queue();
    };
    el('volume').onclick=()=>{volume=!volume;press('volume',volume);queue();};
    el('ema').onclick=()=>{ema=!ema;press('ema',ema);queue();};
    el('rsi').onclick=()=>{rsi=!rsi;press('rsi',rsi);queue();};
    el('profile').onclick=()=>{profile=!profile;press('profile',profile);queue();};
    el('events').onclick=()=>{events=!events;press('events',events);queue();};
    el('crosshair').onclick=el('measure').onclick=e=>{
        measuring=e.currentTarget.id==='measure'&&!measuring;
        selection=drag=null;press('measure',measuring);press('crosshair',!measuring);
        canvas.style.touchAction=measuring?'none':'pan-y';queue();
    };
    el('expand').onclick=()=>press('expand',document.body.classList.toggle('wide'));
    new ResizeObserver(queue).observe(canvas);
    function inspect(index) {
        if(!rows[index])return;
        if(!events)el('events').click();
        if(measuring)el('crosshair').click();
        limit=Math.min(rows.length,canvas.clientWidth<600?36:78);
        back=clamp(rows.length-index-Math.ceil(limit/2),0,rows.length-limit);
        follow=back===0;
        cursor=null;
        queue();
        const time=rows[index][0];
        requestAnimationFrame(()=>{
            if(!step || !rows[index] || rows[index][0]!==time)return;
            cursor={x:8+(index-rows.length+back+limit+.5)*step,y:-1};
            queue();
        });
    }
    return {update,reset,inspect,crossings:()=>values.crossings};
}
