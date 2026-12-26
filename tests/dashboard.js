// Run in the generated snapshot using agent-browser eval --stdin.
(async () => {
    const el = id => document.getElementById(id);
    const assert = (ok, message) => {if (!ok) throw new Error(message);};
    const select = (id, index) => {
        el(id).selectedIndex=index;
        el(id).dispatchEvent(new Event('change'));
    };
    const pages = Array.from(document.querySelectorAll('nav button'));
    for (const button of pages) {
        button.click();
        assert(document.documentElement.scrollWidth <= innerWidth,button.textContent+' overflow');
        assert(el('view').childElementCount>0,button.textContent);
        switch (button.dataset.page) {
            case 'overview':
                select('strategy',0);
                assert(el('view').textContent.includes('No assets held'),'NoTrade');
                select('strategy',1);
                assert(el('view').textContent.includes('REEF') && el('chart').querySelector('svg'),'Portfolio');
                break;
            case 'markets':
                select('asset',2);
                select('field',1);
                assert(el('features').textContent.includes('Closed'),'Closure');
                break;
            case 'paper':
                el('step').click();
                assert(el('cursor').value==='1','Step');
                el('play').click();
                el('play').click();
                el('restart').click();
                assert(el('cursor').value==='0','Restart');
                break;
            case 'tests':
                select('exit',4);
                assert(el('costs').textContent.includes('0 bp'),'Zero cost');
                break;
            case 'research':
                if(el('run')) {
                    for(let i=0;i<5;i++){
                        select('fixture',i);
                        await el('run').onclick();
                        const result=JSON.parse(el('result').textContent);
                        assert(result.synthetic && result.journal.length>0,'WASM '+i);
                        if(i===0)assert(result.cash_minor==='10018','FX-01');
                    }
                }
                break;
            case 'scanner':
                el('search').value='!';
                el('search').dispatchEvent(new Event('input'));
                assert(el('pools').textContent.includes('No saved pools'),'Filter');
                el('search').value='';
                select('sort',1);
                assert(el('pools').querySelectorAll('details').length>0,'Pools');
                break;
        }
    }
    const result={width:innerWidth, pages:pages.length, wasm:!!JSON.parse(el('data').textContent).wasm,
        loadMs:performance.getEntriesByType('navigation')[0].loadEventEnd};
    pages[0].click();
    return result;
})()
