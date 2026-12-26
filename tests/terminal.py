"""Optional Chromium smoke test with intercepted, synthetic network responses."""
import os
import re
from pathlib import Path
from playwright.sync_api import sync_playwright

POOL = 'A' * 43
MINT = 'B' * 43
QUOTE = 'C' * 43
ROOT = Path(__file__).resolve().parents[1]


def intercept(route):
    url = route.request.url
    if '/ohlcv/' in url:
        data = {'meta': {'base': {'address': MINT}}, 'data': {'attributes': {
            'ohlcv_list': [[1800, 3, 5, 2, 4, 20], [1500, 2, 3, 1, 3, 10],
                           [1200, 3, 2, 1, 3, 10], [900, 2, 3, 1, 3, None]]}}}
    elif '/trades' in url:
        data = {'data': [{'attributes': {'block_timestamp': '2026-01-01T00:00:00Z',
                                         'to_token_address': MINT, 'volume_in_usd': '10'}}]}
    elif 'new_pools' in url or 'trending_pools' in url:
        pool = {'attributes': {'address': POOL, 'name': '<b>TEST / SOL'},
                'relationships': {'base_token': {'data': {'id': 'solana_' + MINT}}}}
        data = {'data': [pool, pool]}
    elif 'dexscreener.com' in url:
        address = url.split('/')[-1].split(',')[0] if '/pairs/' in url else POOL
        data = {'pairs': [{'chainId': 'solana', 'pairAddress': address,
                           'baseToken': {'address': MINT, 'symbol': 'QF'},
                           'quoteToken': {'address': QUOTE, 'symbol': 'SOL'}}]}
    else:
        raise AssertionError(url)
    route.fulfill(json=data, headers={'Access-Control-Allow-Origin': '*'})


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM'))
    page = browser.new_page()
    page.set_default_timeout(4000)
    errors = []
    page.on('pageerror', lambda error: errors.append(error))
    page.route(re.compile('^https://'), intercept)
    page.add_init_script('''window.WebSocket = class {
      constructor() {setTimeout(()=>this.onopen(),0)}
      send(raw) {
        if (JSON.parse(raw).method==='subscribeNewToken')
          this.onmessage({data:JSON.stringify({mint:'D'.repeat(43),signature:'C'.repeat(86),
            txType:'create',symbol:'LAUNCH'})});
      }
      close() {}
    }''')
    page.goto((ROOT / 'apps/dashboard/terminal.html').as_uri())
    page.locator('#rows tr').first.wait_for()
    assert page.evaluate('candles.map(r => r[0])') == [1500, 1800]
    assert page.evaluate('parseCandles({meta:{base:{address:current}},data:{attributes:{ohlcv_list:[]}}}, current, 60).length') == 0
    assert page.evaluate('trades[0].side') == 'buy'
    assert page.evaluate("""recoverChart(current, pools.get(current).mint, '1h', 3600) === ''""")
    assert page.evaluate("""recoverChart(current, pools.get(current).mint, frame, 300).includes('Cached')""")
    page.click('#line')
    assert page.get_attribute('#line', 'aria-pressed') == 'true'
    page.click('#switcher button:last-child')
    assert page.locator('#rows tr').count() == 2
    for width in [1440, 1280, 1024, 850, 768, 390, 360]:
        page.set_viewport_size({'width': width, 'height': 850})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
    page.click('#launchpad')
    page.locator('#launchRows button').first.wait_for()
    assert 'LAUNCH' in page.inner_text('#launchRows')
    page.click('#hideStream')
    page.click('#scanner')
    page.locator('#results button').first.wait_for()
    assert page.locator('#results button').count() == 1
    assert '<B>TEST' in page.inner_text('#results')
    page.click('#results button')
    assert page.evaluate('current') == POOL
    page.click('#identity button')
    page.click('#favorites')
    page.locator('#results button').first.wait_for()
    assert page.locator('#results button').count() == 1
    page.keyboard.press('Escape')
    page.click('#find')
    page.fill('#query', 'QF')
    page.press('#query', 'Enter')
    page.locator('#results button').first.wait_for()
    assert not errors, errors
    browser.close()
    print('Terminal smoke test passed')
