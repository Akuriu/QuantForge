// Feed the native parity test's --nocapture output to stdin.
import { readFileSync } from 'node:fs';
import { strict as assert } from 'node:assert';

const vectors = readFileSync(0, 'utf8').split('\n').filter(line => line.startsWith('vector '));
assert.equal(vectors.length, 35);
const cases = [1, 2].map(n => JSON.parse(readFileSync('fixtures/fx0' + n + '.json', 'utf8')));
for (const n of [3, 4, 5]) cases.push(readFileSync('fixtures/fx0' + n + '.jsonl', 'utf8'));
const lines = readFileSync('fixtures/fx02.jsonl', 'utf8');
const moduleBytes = readFileSync('target/wasm/quantforge_wasm_bg.wasm');

async function check(bindings, bytes, vectors, cases, lines) {
    const { default: init, replay, replayMarket } = await import(bindings);
    const { memory } = await init({ module_or_path: bytes });
    const encode = s => new TextEncoder().encode(s);
    const run = s => replay(encode(s), false);
    const equal = (actual, expected) => {
        if (actual !== expected) throw new Error(JSON.stringify({ actual, expected }));
    };
    const seen = new Set();
    for (const line of vectors) {
        const [, id, fee, expected] = line.split(' ');
        const scenario = structuredClone(cases[id - 1]);
        if (fee === 'market') {
            equal(replayMarket(encode(scenario)), expected);
        } else {
            for (const event of scenario.events) if ('fee_minor' in event) event.fee_minor = fee;
            equal(run(JSON.stringify(scenario)), expected);
        }
        seen.add(id + '-' + fee);
    }
    equal(seen.size, 35);
    equal(replay(encode(lines), true), run(JSON.stringify(cases[1])));
    equal(JSON.parse(run('{}')).error.code, 'InvalidRecord');
    equal(JSON.parse(replay(new Uint8Array(1048577), false)).error.code, 'InputTooLarge');
    const bad = structuredClone(cases[0]);
    bad.events[1].seq = 1;
    equal(JSON.parse(run(JSON.stringify(bad))).error.reason, 'DuplicateEvent');
    const large = structuredClone(cases[0]);
    large.events = Array.from({length: 1000}, (_, i) => ({...cases[0].events[i % 2], seq:i, received_ms:i}));
    const data = encode(JSON.stringify(large));
    equal(JSON.parse(replay(data, false)).cash_minor, '19000');
    const ms = [];
    for (let i = 0; i < 3; i++) {
        const start = performance.now();
        const result = replay(data, false);
        ms.push(performance.now() - start);
        equal(JSON.parse(result).journal.length, 1000);
    }
    ms.sort((a,b) => a-b);
    return { runtime:navigator.userAgent, parity:seen.size, ms, memoryBytes:memory.buffer.byteLength };
}

if (process.argv.includes('--browser')) {
    const js = readFileSync('target/wasm/quantforge_wasm.js').toString('base64');
    const wasm = moduleBytes.toString('base64');
    console.log('(' + check + ')("data:text/javascript;base64,' + js +
        '",Uint8Array.from(atob("' + wasm + '"),c=>c.charCodeAt(0)),' +
        [vectors,cases,lines].map(x => JSON.stringify(x)).join(',') + ')');
} else {
    console.log(await check('../target/wasm/quantforge_wasm.js', moduleBytes, vectors, cases, lines));
}
