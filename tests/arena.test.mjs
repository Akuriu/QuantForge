import {test} from 'node:test';
import assert from 'node:assert/strict';
import {Arena,leader,evidence,support,methods} from '../research/arena.mjs';
import {Replay} from '../research/playback.mjs';

function tape(){
    const t={schema:'qf-replay/1',start:0,live:180,step:60,horizon:10,end:820,stop:3,
        names:['volume'],capital:100000,signals:[],settlements:[],barriers:[],extra_names:['depth'],extra:[]};
    for(let i=0;i<400;i++){
        const at=i*2;
        t.signals.push([at,[i%4],true]);
        t.extra.push([i%4]);
        for(const k of [0,1]){
            t.settlements.push([at+5,i,k,940+50*(i%4),true]);
            t.barriers.push([at+3,i,k,900+80*(i%4),true,'timer']);
        }
    }
    return t;
}
test('baseline matches V19. Rewind and pacing preserve every arm including pilot',()=>{
    const src=tape(), batch=new Arena(src).advance(src.end).export();
    const ref=new Replay(src).advance(src.end);
    const slow=new Arena(src);
    for(let i=0;i<=src.end;i+=2)slow.advance(i);
    assert.deepEqual(batch,slow.export());
    assert.deepEqual(slow.advance(7).advance(src.end).export(),batch);
    for(const k of [0,1]){
        const original=ref.books[k].adaptive.summary();
        for(const [key,value] of Object.entries(original))assert.equal(batch.results.v19.accounts[k][key],value);
        const pilot=batch.results.pilot.accounts[k];
        assert.ok(pilot.closed>0);
        assert.equal(pilot.cash,src.capital+pilot.conservative);
    }
});
test('future settlements, enriched features and signals cannot change a prefix',()=>{
    const src=tape(), altered=structuredClone(src);
    for(const rows of [altered.barriers,altered.settlements])for(const s of rows)if(s[0]>354)s[3]=0;
    for(const [i,s] of altered.signals.entries())if(s[0]>354){s[1][0]=200;altered.extra[i][0]=-3;}
    assert.deepEqual(new Arena(src).advance(354).export(),new Arena(altered).advance(354).export());
    assert.notDeepEqual(new Arena(src).advance(820).export(),new Arena(altered).advance(820).export());
});
test('shadow observations expire, a single winner cannot qualify, ties resolve in declared order',()=>{
    const wins=Array.from({length:10},()=>({v19:1,crowd:1}));
    assert.equal(leader(wins.slice(1)),null);
    assert.equal(leader(wins),'v19');
    assert.equal(leader([...wins,...Array(100).fill({})]),null);
    assert.equal(leader([...wins,...Array(10).fill({blend:3})]),'blend');
    assert.equal(evidence(Array(19).fill(1)),false);
    assert.equal(evidence([100,...Array(19).fill(-1)]),false);
    assert.equal(evidence(Array(20).fill(1)),true);
    assert.equal(evidence([...Array(20).fill(1),...Array(40).fill(-1)]),false);
});
test('no pilot opening before ten fully matured stress outcomes',()=>{
    const src=tape(), a=new Arena(src).advance(820).export();
    const first=a.results.pilot.forecasts.find(r=>r.chosen);
    const prior=a.results[first.chosen].forecasts.filter(r=>r.t+src.horizon<first.t && r.take);
    assert.equal(prior.length,10);
    for(const row of a.results.pilot.accounts[0].trades)assert.equal(row.at,src.signals[row.i][0]+3);
});
test('novelty excludes self matches and ignores later data',()=>{
    const test=support([{x:[0]},{x:[1]},{x:[3]}],{mean:[0],scale:[1]});
    assert.equal(test.limit,4);
    const src=tape();src.signals[95][1][0]=1000;
    const a=new Arena(src).advance(190).export().results;
    assert.equal(a.v19.forecasts.at(-1).familiar,false);
    assert.equal(a.familiar.forecasts.at(-1).take,false);
});
test('blocked barrier positions cannot recycle capital, and missing scenarios fail closed',()=>{
    const src=tape();
    for(const s of src.barriers)if(s[2]===0)s[3]=null;
    const r=new Arena(src).advance(820).export();
    assert.equal(r.results.exits.accounts[0].blocked,3);
    assert.equal(r.results.exits.accounts[0].cash,97000);
    assert.deepEqual(Object.keys(r.results),methods);
    src.barriers.pop();
    assert.throws(()=>new Arena(src));
});
