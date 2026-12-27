import test from 'node:test';
import assert from 'node:assert/strict';
import {fit,Replay} from '../research/playback.mjs';

function example() {
    const tape={schema:'qf-replay/1',start:0,live:180,step:60,horizon:10,end:400,
        names:['volume'],capital:100000,stop:3,signals:[],settlements:[]};
    for(let i=0;i<180;i++){
        const t=i*2;
        tape.signals.push([t,[i%4],true]);
        for(const k of [0,1])tape.settlements.push([t+5+k,i,k,980+(i%4)*20,true]);
    }
    tape.settlements.sort((a,b)=>a[0]-b[0]);
    return tape;
}
test('batch and paced replay, seeking and end-of-stream are identical',()=>{
    const src=example(), sim=new Replay(src), ref=new Replay(src).advance(src.end).export();
    for(let t=0;t<=400;t+=2)sim.advance(t);
    assert.deepEqual(sim.export(),ref);
    sim.advance(45);
    assert.equal(sim.training.length,0);
    sim.advance(src.end).advance(src.end);
    assert.deepEqual(sim.export(),ref);
    assert.equal(sim.books[0].adaptive.pending.size,0);
    assert.ok(sim.training.length>=3);
    assert.equal(sim.fixed.n,85);
    for(const row of ref.training)assert.ok(row.through<row.at);
});
test('late answers and prices cannot influence any earlier checkpoint',()=>{
    const src=example(), altered=structuredClone(src);
    for(const ans of altered.settlements)if(ans[0]>243)ans[3]=0;
    for(const row of altered.signals)if(row[0]>243)row[1]=[100];
    assert.deepEqual(new Replay(src).advance(243).export(),new Replay(altered).advance(243).export());
    assert.notDeepEqual(new Replay(src).advance(400).model,new Replay(altered).advance(400).model);
});
test('labels reaching a fit boundary wait for another round',()=>{
    const src=example(),sim=new Replay(src);
    sim.advance(180);
    assert.equal(sim.model.trainedThrough,178);
    assert.equal(sim.training.length,1);
    sim.advance(181);
    assert.equal(sim.examples.length,86);
    assert.equal(sim.model.n,85);
    assert.throws(()=>fit(sim.examples,180));
    assert.equal(sim.forecasts[0].t,180);
});
test('blocked holdings lock slots and cannot realize a gain',()=>{
    const src=example();
    for(const a of src.settlements)if(a[2]===0)a[3]=null;
    const b=new Replay(src).advance(400).books[0].adaptive.summary();
    assert.equal(b.blocked,3);
    assert.equal(b.realized,0);
    assert.equal(b.conservative,-3000);
    assert.ok(b.skipped>0);
});
test('stress rejections cannot teach a fictitious zero return',()=>{
    const src=example();
    for(const a of src.settlements)if(a[2]===1){a[3]=1000;a[4]=false;}
    const sim=new Replay(src).advance(400);
    assert.equal(sim.examples.length,0);
    assert.equal(sim.model,null);
    assert.equal(sim.books[0].adaptive.cash,100000);
});
test('duplicate, missing and out-of-order events fail closed',()=>{
    const src=example();
    for(const mutate of [s=>s.settlements.pop(),s=>s.settlements[1]=s.settlements[0],
        s=>s.settlements[0][0]=0,s=>s.signals[2][0]=1,s=>s.signals[1][1][0]=NaN,s=>s.step=0]){
        const bad=structuredClone(src); mutate(bad);
        assert.throws(()=>new Replay(bad));
    }
});
