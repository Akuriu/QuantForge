// Rebuild the six research arms offline. Never replace a previous run.
import {readFileSync,statSync,writeFileSync,mkdirSync} from 'node:fs';
import {join} from 'node:path';
import {Arena,methods} from './arena.mjs';

const [path,out]=process.argv.slice(2);
if(!path||!out||statSync(path).size>5000000)throw Error('Use contest.mjs INPUT NEW_DIRECTORY');
const data=JSON.parse(readFileSync(path,'utf8'));
const jobs=Object.entries(data).map(([name,tape])=>{
    if(!['october','summer'].includes(name)||tape.key!==name)throw Error('Unknown archive');
    return [name,new Arena(tape)];
});
if(!jobs.length)throw Error('No input');
mkdirSync(out);
for(const [name,arena] of jobs) {
    const report=arena.advance(arena.tape.end).export();
    writeFileSync(join(out,name+'.json'),JSON.stringify(report),{flag:'wx'});
    const pct=v=>v===null?'n/a':(100*v/report.capital).toFixed(3)+'%';
    console.log(name,'standard / stressed, net / without best / drawdown in initial capital / closed / blocked');
    for(const k of methods)console.log(k,report.results[k].accounts.map(a=>
        [pct(a.conservative),pct(a.withoutBest),pct(a.drawdown),a.closed,a.blocked].join(' ')).join('  |  '));
}
