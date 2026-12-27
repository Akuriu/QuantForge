// Capture once from public providers, or summarize a local authorized post export.
import {readFileSync,statSync} from 'node:fs';
import {collect,summarize} from '../cloud/attention.mjs';

async function read(url) {
    const res=await fetch(url,{redirect:'error',signal:AbortSignal.timeout(10000)});
    if(!res.ok)throw Error('Unavailable');
    const chunks=[];
    let size=0;
    for await(const c of res.body) {
        size+=c.length;
        if(size>1500000)throw Error('Oversized payload');
        chunks.push(c);
    }
    return JSON.parse(Buffer.concat(chunks).toString('utf8'));
}
const [source,stamp]=process.argv.slice(2);
if(source==='--public') {
    console.log(JSON.stringify(await collect(read)));
} else {
    if(!source || !stamp || statSync(source).size>8000000)throw Error('Expected file and UTC cutoff in ms');
    const rows=readFileSync(source,'utf8').trim().split(/\r?\n/).map(s=>JSON.parse(s));
    console.log(JSON.stringify(summarize(rows,Number(stamp))));
}
