# Connected terminal and launch discovery

## Launch stream and background recording

**Launches** listens for Pump.fun token creations and migrations through PumpPortal. The standalone file only listens while visible with Auto on. Use one tab. Click a mint to search for its pools; a fresh launch may not yet be indexed. No per-trade streaming subscription is used. **Scanner** still covers recent Solana pools across providers.

To continue recording with the computer off, deploy the [private Cloudflare recorder](../cloud/README.md) once. A Git checkout alone does not activate a server. After deploying, use the Worker URL instead of the direct file.

## Connected Solana terminal · V6

Open [../apps/dashboard/terminal.html](../apps/dashboard/terminal.html) from a local checkout in a modern browser. No Rust build, wallet, API key or JavaScript package manager is required. To transfer a single HTML file to another device, run:

```sh
python3 scripts/terminal.py QuantForge-V7.html
```

Open the file in a browser with JavaScript and Internet access. The packer only writes a new file. The original `cargo run -- dashboard` command still produces the isolated, offline simulation report. No public hosting is required.

- Start with BONK/SOL or search by symbol, mint or pool with **/**. Verify the mint and pool before interpreting symbols. The sidebar is a short list of examples, not the searchable universe. Star up to 20 pools in browser storage.
- Use **Markets**, **New pools** or **Launches** beside the chart. The compact new-pools panel requests the first page when selected and about every 30 s while active. Open the full scanner for pagination. Launches shares one connection with the full stream. On a phone, scroll past the chart for these panels or use the bottom navigation.
- Select a time window in **Pool activity** for rolling buy and sell counts. **Flow** instead groups the available recent swaps by count, oldest first, and sums USD amounts by direction. Missing amounts are excluded. This sample can cover a different period than the rolling counts.
- **Scanner → New pools** shows recent Solana pool listings (including non-memecoins), with age based on pool creation, not the token launch. **Trending** is a separate sample. Page one refreshes while the scanner is visible and Auto is on. The new-pools view keeps up to 120 recent entries until closed and tries up to three pages per refresh to find overlaps. Other pages are provider pages, so duplicates across pages and omissions are possible. Results depend on indexing, network delays and quotas. Search falls back to GeckoTerminal if DEX Screener returns no Solana matches.
- Prices, activity and market metrics use [DEX Screener](https://docs.dexscreener.com/api/reference) or the indicated fallback. Token icons may load from its CDN. [GeckoTerminal](https://api.geckoterminal.com/docs/index.html) supplies USD candles, recent trades, new and trending pools. Queries and selected public addresses go directly to these providers. No API credentials, private keys or orders are used. Data is subject to provider terms and may be delayed or unavailable.
- The chart shows up to 200 bars at 1m, 5m, 15m, 1h, 4h or 1d. The last bar may be incomplete. If a fetch fails, the last successful chart in this tab can be restored for up to one hour for the same pool, mint and interval, marked as cached. Missing intervals are compressed and marked with dashed vertical lines. EMA 20 restarts after gaps. Drag to pan, scroll to zoom, double click to reset, Escape to leave expanded view. A single new candle does not form a price history.
- **Chart tools** include a ruler (drag between closes), a volume profile and EMA markers. The profile assigns each visible candle's entire USD volume to its closing price bin and colors it by candle direction. It does not measure order book depth or actual volume at each trade price.
- **Signal lab** marks historical changes of side around EMA 20. Click a row to center the chart on that candle. The timestamp is the candle end in UTC. Bars still forming at request time are excluded from the journal, even on cache recovery. The provider may revise its data. EMA starts from the mean of 20 closes. RSI 14 uses Wilder smoothing, with a value of 50 for an entirely flat window. Both restart after gaps. The chart can show provisional values. No signals are predictions or orders.
- In a visible tab, Auto requests DEX Screener quotes every 5 s when idle. Historical bars and sample swaps refresh approximately every 30 s, subject to caching, timeouts and rate limits. These are polling targets, not guaranteed freshness. The app limits GeckoTerminal calls per tab and backs off on HTTP 429. Selected quotes and candles may have different timestamps. The trades tab is a sample of recent swaps with provider-flagged anomalies omitted. Stored watchlist addresses are local to the browser. The terminal does not write to the research database or send quotes to the simulator.

Optional offline browser smoke check with Python Playwright and Chromium installed: `python3 tests/terminal.py`. Use the `CHROMIUM` environment variable to select an existing executable. Network responses in this check are synthetic.

