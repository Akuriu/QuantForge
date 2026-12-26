import {test} from 'node:test';
import assert from 'node:assert/strict';
import {Cohort,backoff,bucketMs} from '../cloud/cohort.mjs';
const id=n=>'Q'.repeat(32)+String.fromCharCode(65+n%8)+String.fromCharCode(65+Math.floor(n/8));
test('admission cadence, upper bound and two hour expiry',()=>{
    const c=new Cohort();
    for(let i=0;i<60;i++) {
        c.admit(id(i),120000*i);
        c.admit('Z'.repeat(33),120000*i+1);
    }
    assert.equal(c.pinned.size,60);
    assert.ok(!c.pinned.has('Z'.repeat(33)));
    c.admit('x'.repeat(34),7200000);
    assert.equal(c.pinned.size,60);
    assert.ok(!c.pinned.has(id(0)));
});
test('all pins rotate within six rounds, with deduplicated general traffic',()=>{
    const c=new Cohort(), general=new Map(), seen=new Set();
    for(let i=0;i<60;i++){c.admit(id(i),120000*i);general.set(id(i),0);}
    for(let i=0;i<100;i++)general.set('Y'.repeat(32)+i,0);
    for(let i=0;i<6;i++) {
        const ids=c.requests(7080000+i*10000,general);
        assert.equal(new Set(ids).size,30);
        ids.slice(0,10).forEach(m=>seen.add(m));
    }
    assert.equal(seen.size,60);
});
test('latest receipt, unpriced mint, outage, counters and restart survive a checkpoint',()=>{
    const c=new Cohort();
    c.admit(id(0),100);c.admit(id(1),120200);
    c.collect(121000,[{mint:id(0),priceUsd:'9'}],false,2);
    c.collect(122000,[{mint:id(0),priceUsd:'10'}],false,0);
    c.collect(123000,[],true,1);
    const copy=new Cohort(JSON.parse(JSON.stringify(c.snapshot())));
    const done=copy.collect(3*bucketMs,[],true,0);
    assert.equal(done.end,bucketMs);
    assert.equal(done.points[0].priceUsd,'10');
    assert.equal(done.points[1].received,null);
    assert.equal(done.failedRounds,1);assert.equal(done.droppedEvents,3);
    assert.throws(()=>copy.collect(0,[],false,0),/clock reversal/);
});
test('HTTP date, delay and invalid retry headers',()=>{
    assert.equal(backoff('Thu, 01 Jan 1970 00:03:00 GMT',0),180000);
    assert.equal(backoff('150',3000),153000);
    assert.equal(backoff('oops',1000),61000);
});
test('new pin gets a fast slot, checkpoints retain the early window',()=>{
    const c=new Cohort();
    for(let i=0;i<30;i++)c.admit(id(i),120000*i);
    const t=29*120000;
    const ids=c.requests(t+10000,new Map());
    assert.ok(ids.includes(id(29)));
    assert.equal(new Set(ids).size,ids.length);
    c.collect(t+10000,[{mint:id(29),priceUsd:'1'}],false,0);
    const restored=new Cohort(c.snapshot());
    const batch=restored.collect(t+bucketMs,[],false,0);
    assert.equal(batch.early.length,1);
    assert.equal(batch.early[0].received,t+10000);
    assert.ok(restored.requests(t+700000,new Map()).includes(id(29)));
});
