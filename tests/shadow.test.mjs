import test from 'node:test';
import assert from 'node:assert/strict';
import {Shadow} from '../cloud/forward.mjs';
import {summarize,snapshot,collect} from '../cloud/attention.mjs';

const mint='K'.repeat(40)+'pump',pool='P'.repeat(44);
const q={mint,pool,priceUsd:'1e-6',liquidityUsd:'6500'};
const post={source:'x',mint,author:'a',text:'mention',id:'1',published:999900,received:1000000};

test('unavailable sources are null and ads are distinct',async()=>{
    const s=await collect(async url=>{
        if(url.includes('boosts'))return [{tokenAddress:mint,chainId:'solana'}];
        throw Error('offline');
    });
    assert.equal(s.counts.posts,null);
    assert.deepEqual(s.tokens,[{mint,paidPlacement:true}]);
});

test('public attention uses only earlier, fresh, deduplicated observations',()=>{
    const rows=[post,post,{...post,id:'2',author:'b'},{...post,id:'3',author:'c'},
        {...post,id:'4',received:1000010},{...post,id:'5',published:100}];
    const [stats]=summarize(rows,1000000);
    assert.deepEqual([stats.mentions,stats.authors,stats.duplicateHeavy,stats.rising],[3,3,true,false]);
    assert.ok(!JSON.stringify(stats).includes('mention"'));
    const res=snapshot({posts:[{visibility:'public',content:'<p>'+mint+'</p>',
        account:{id:'b'},created_at:new Date(999900).toISOString(),id:'8'}]},1000000);
    assert.equal(res.tokens[0].mentions.authors,1);
});

test('shadow resumes reservations, charges both sides and settles only once',()=>{
    const s=new Shadow();
    s.admit(mint,0);s.admit(mint,1);
    assert.deepEqual(s.requests(),[mint]);
    assert.deepEqual(s.update(29000,[q]),[]);
    s.update(30000,[q]);
    assert.equal(s.cash,99000);
    const saved=new Shadow(JSON.parse(JSON.stringify(s.save())));
    assert.deepEqual(saved.update(30000,[q]),[]);
    saved.update(40000,[q]);
    assert.deepEqual(saved.update(161000,[q]),[]);
    const rows=saved.update(162000,[q]);
    assert.equal(rows[0].cents,969);
    assert.equal(saved.cash,99969);
    assert.equal(saved.realized,-31);
    assert.deepEqual(saved.update(173000,[q]),[]);
    assert.throws(()=>saved.update(50000,[]));
});

test('different pool cancels entry, missing exit never frees reserved money',()=>{
    const s=new Shadow();
    s.admit(mint,0);s.update(31000,[q]);s.update(42000,[{...q,pool:mint}]);
    assert.equal(s.cash,100000);
    const b=new Shadow();
    b.admit(mint,0);b.update(31000,[q]);b.update(42000,[q]);
    b.update(170000,[{...q,pool:mint}]);b.update(230000,[q]);
    assert.equal(b.cash,99000);
    assert.equal(b.realized,0);
    assert.equal(b.positions.get(mint).stage,'blocked');
});

test('proxy capacity and expiration are bounded',()=>{
    const s=new Shadow();
    const rows=['A','B','C','D'].map(k=>({...q,mint:k.repeat(44)}));
    for(const row of rows)s.admit(row.mint,0);
    s.update(30000,rows);
    assert.equal(s.counts.risk_limit,1);
    s.update(62000,[]);
    assert.equal(s.cash,100000);
    assert.equal(s.positions.size,0);
});
