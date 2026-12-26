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

function mountChart(price, compact, utc) {
    const el = id => document.getElementById(id);
    const canvas = el('chart'), ctx = canvas.getContext('2d');
    const green = '#32d4a3', pink = '#ff627f', purple = '#b398ff';
    let rows = [], averages = [], interval, cursor, drag, frame, step;
    let limit, back, follow = true, line = false, volume = true, ema = true;
    const clamp = (x,min,max) => Math.min(max,Math.max(min,x));
    function queue() {
        if (!frame) frame = requestAnimationFrame(paint);
    }
    function reset() {
        limit = canvas.clientWidth < 600 ? 52 : 112;
        back = 0;
        cursor = drag = null;
        follow = true;
        queue();
    }
    function update(data, seconds, fresh) {
        const anchor = rows[rows.length-1-back]?.[0];
        rows = data;
        interval = seconds;
        // Seed EMA with the first 20 consecutive closes. Restart after gaps.
        let sum = 0, count = 0, avg;
        averages = rows.map(([t,,,,close],i)=>{
            if (i && t - rows[i-1][0] !== interval) {count=0;sum=0;}
            if (++count<=20) {sum+=close;avg=sum/count;}
            else avg+=(close-avg)*2/21;
            return count>=20 ? avg : null;
        });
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
        if (!rows.length) { el('legend').replaceChildren();return; }
        ctx.font = '11px ui-monospace, monospace';
        ctx.textBaseline = 'middle';
        const segment = (x,y,x2,y2,color,dash=[])=>{
            ctx.strokeStyle=color;ctx.setLineDash(dash);ctx.beginPath();
            ctx.moveTo(x,y);ctx.lineTo(x2,y2);ctx.stroke();ctx.setLineDash([]);
        };
        const label = (txt,x,y,color='#8795ac',align='left')=>{
            ctx.fillStyle=color;ctx.textAlign=align;ctx.fillText(txt,x,y);
        };
        const axis = width-89, left = 9, bottom = height-26;
        const base = volume ? bottom - Math.round(height*.18) : bottom;
        const count = Math.min(limit,rows.length);
        back = clamp(back,0,rows.length-count);
        const first = rows.length-back-count;
        const visible = rows.slice(first,first+count);
        const av = averages.slice(first,first+count);
        step = (axis-left-14)/count;
        const x = i=>left+(i+.5)*step;
        const extremes = visible.flatMap(r=>[r[2],r[3]]);
        if (ema) extremes.push(...av.filter(Number.isFinite));
        const hi = Math.max(...extremes), lo = Math.min(...extremes);
        const pad = (hi-lo)*.085 || hi*.01;
        const y = n=>8+(hi+pad-n)/(hi-lo+2*pad)*(base-16);
        const grids = Math.max(2,Math.floor(base/52));
        for (let i=0; i<=grids; i++) {
            const p = lo+(hi-lo)*i/grids;
            if (hi===lo && i) break;
            segment(0,y(p),axis,y(p),'#202633');
            if (Math.abs(y(p)-y(visible.at(-1)[4]))>17)label(price(p),axis+7,y(p));
        }
        const tick = Math.max(1,Math.ceil(82/step));
        const date = t=>{
            const iso=new Date(t*1000).toISOString();
            if(interval>=86400)return iso.slice(5,10);
            return interval>=3600 ? iso.slice(5,10)+' '+iso.slice(11,13)+'h' : utc(t*1000).slice(0,5);
        };
        for (let i=Math.floor(tick/2); i<count; i+=tick) {
            if(x(i)<20)continue;
            segment(x(i),0,x(i),bottom,'#1c222f');
            label(date(visible[i][0]),x(i),height-12,undefined,'center');
        }
        label('UTC',axis+7,height-12);
        const maxVol = Math.max(...visible.map(r=>r[5])) || 1;
        const bar = Math.max(1,Math.min(18,Math.floor(step*.74)));
        visible.forEach(([t,o,h,l,c,v],i)=>{
            const center=x(i), col=c>=o?green:pink;
            const gap=i && t-visible[i-1][0]!==interval;
            if(gap) segment(center-step/2,0,center-step/2,bottom,'#a08451',[3,5]);
            if(volume) {
                ctx.fillStyle=col+'80';
                ctx.fillRect(center-bar/2,bottom,bar,-(bottom-base-6)*v/maxVol);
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
                segment(x(i-1),y(av[i-1]),center,y(av[i]),purple);
        });
        const last=visible.at(-1), mark=last[4]>=last[1]?green:pink;
        segment(0,y(last[4]),axis,y(last[4]),mark+'ac',[3,4]);
        ctx.fillStyle=mark;ctx.fillRect(axis,y(last[4])-10,89,20);
        label(price(last[4]),axis+7,y(last[4]),'#061115');
        let index = count-1;
        if(cursor && !drag && cursor.x<=axis) {
            index = clamp(Math.floor((cursor.x-left)/step),0,count-1);
            segment(x(index),0,x(index),bottom,'#9ba6bd',[3,4]);
            segment(0,cursor.y,axis,cursor.y,'#9ba6bd',[3,4]);
            const pos=clamp(x(index),66,axis-32);
            ctx.fillStyle='#374159';ctx.fillRect(pos-62,bottom,124,23);
            label(new Date(visible[index][0]*1000).toISOString().slice(0,16).replace('T',' '),pos,bottom+12,'white','center');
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
    };
    canvas.onpointermove=e=>{
        const box=canvas.getBoundingClientRect();
        cursor={x:e.clientX-box.left,y:e.clientY-box.top};
        if(drag) {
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
    el('expand').onclick=()=>press('expand',document.body.classList.toggle('wide'));
    new ResizeObserver(queue).observe(canvas);
    return {update,reset};
}
