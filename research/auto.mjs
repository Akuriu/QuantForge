// Batch runner for the same learner used in the offline player.
import {readFileSync,statSync,writeFileSync,mkdirSync} from 'node:fs';
import {join} from 'node:path';
import {Replay} from './playback.mjs';

const [path,output]=process.argv.slice(2);
if(!path||!output||statSync(path).size>5000000)throw Error('Use auto.mjs markets.json NEW_DIRECTORY');
const data=JSON.parse(readFileSync(path,'utf8'));
const jobs=Object.entries(data).map(([name,tape])=>{
    if(!['october','summer'].includes(name)||tape.key!==name)throw Error('Unexpected market');
    return [name,new Replay(tape)];
});
if(!jobs.length)throw Error('No input');
mkdirSync(output);
for(const [name,sim] of jobs) {
    const result=sim.advance(sim.tape.end).export();
    writeFileSync(join(output,name+'.json'),JSON.stringify(result),{flag:'wx'});
    const pct=v=>(v*100/result.capital).toFixed(3)+'%';
    console.log(name,result.examples,'matured examples,',result.training.length,'fits');
    for(const [k,b] of result.portfolios.entries())console.log(k?'stress':'standard',
        'adaptive',pct(b.adaptive.conservative),'fixed',pct(b.fixed.conservative),
        'blocked',b.adaptive.blocked);
}
