import {test} from 'node:test';
import assert from 'node:assert/strict';
import {samples,normalizePools} from '../cloud/samples.mjs';

const mint='A'.repeat(43), id='B'.repeat(44);
const data={mint,signature:'C'.repeat(86),txType:'create',symbol:'QF',marketCapSol:1};
const launch=globalThis.QFLaunches;

test('only free subscriptions, no wallet or metered calls',()=>{
    const sent=[];
    launch.subscribe({send:raw=>sent.push(JSON.parse(raw))});
    assert.deepEqual(sent,[{method:'subscribeNewToken'},{method:'subscribeMigration'}]);
});
test('launch records use receipt time and reject unrelated events',()=>{
    const raw=JSON.stringify({...data,traderPublicKey:mint,received:1});
    const result=launch.parse(raw,33);
    assert.equal(result.received,33);
    assert.ok(!('traderPublicKey' in result));
    assert.equal(launch.key(result),launch.key(launch.parse(raw,44)));
    assert.equal(launch.parse(JSON.stringify({...data,txType:'migrate'}),50).kind,'migration');
    for(const input of ['{','null','x'.repeat(40000),JSON.stringify({...data,txType:'buy'}),
        JSON.stringify({...data,mint:'../fake'}),JSON.stringify({message:'subscribed'})])
        assert.equal(launch.parse(input,1),undefined);
});
test('round preserves unpriced mints and tracks selected pool',()=>{
    const pair={chainId:'solana',baseToken:{address:mint},pairAddress:id,priceUsd:'0.003'};
    const rows=samples([pair,{...pair,liquidity:{usd:50},pairAddress:mint},{...pair,chainId:'other',liquidity:{usd:70}}],[mint,id]);
    assert.equal(rows[0].pool,mint);assert.equal(rows[0].priceUsd,'0.003');
    assert.equal(rows[1].priceUsd,null);
});
test('only Solana base mints are added, duplicate pools collapsed',()=>{
    const pool={attributes:{address:id},relationships:{base_token:{data:{id:'solana_'+mint}}}};
    const rows=normalizePools({data:[pool,pool,null,{attributes:{address:id}}]});
    assert.equal(rows.length,1);assert.equal(rows[0].mint,mint);assert.equal(rows[0].created,null);
});
