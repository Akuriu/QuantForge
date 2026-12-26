# Private Solana launch recorder

The cloud component is optional. The portable HTML file has **no background storage**. Use only one PumpPortal connection: after deploying this recorder, open the authenticated Worker URL on all your devices instead of the standalone file.

## Set up from a phone

1. In Cloudflare Workers & Pages, import the existing GitHub repository. Give Cloudflare access to this repository only. Select the production branch `cloud/v12`. Keep the **repository root** as the build directory (the worker imports shared frontend files). Use the project name `quantforge-live`.
2. Leave the build command empty. Use `npx wrangler@4.177.0 deploy --config cloud/wrangler.jsonc` for the deploy command. Review the branch and plan before accepting. No paid features or wallet are required. The first deployment fails closed with HTTP 503 until configured.
3. In the deployed Worker's settings, add an encrypted **runtime secret** named `QF_PASSWORD` (20–128 printable ASCII characters without spaces, randomly generated, unique). Save and deploy the change. Never put this in Git, a URL, chat, or a build log. Use the Worker HTTPS address with login `qf` and that password. Disable automatic deployments if you want to review future updates first.
4. Look at `/health`. Verify that `state` becomes `receiving`, `lastEvent` and `saved` advance, and that `dex` and `pools` become `ok`. Check again after closing the terminal for several minutes. A heartbeat alone does not mean the upstream service is healthy.
5. The **Launches** panel opens a shared same-origin event stream. `/archive` downloads up to 60 oldest retained batches as NDJSON; request `/archive?after=TIMESTAMP` using the last saved millisecond timestamp for the next page. Stop on an empty page. Files are private. Compare consecutive timestamps, health, event counts and dropped fields before using any records.

To suspend collection remove the runtime secret and deploy that change. To remove retained data completely delete the Worker and its Durable Object namespace after exporting anything you want to keep. Never expose a development preview or shared password publicly.

## What runs when the terminal is closed

A minute cron starts or recovers one SQLite Durable Object. Its recurring alarm targets a 10 s flush, independently of open pages. One outbound PumpPortal socket subscribes only to free creation and migration events. Every connected browser uses the same relay. A failed connection retries with capped backoff. Missed events cannot be replayed automatically. The 100-item browser list is a short view; the relay restores recent entries from up to 12 batches after a restart. No unattended execution of trades.

The collector samples up to 20 recently indexed Solana pools from GeckoTerminal about every 30 s. It rotates up to 30 mints per cycle from up to 300 tracked mints through DEX Screener, preferring higher disclosed liquidity among returned pools and retaining the pool address. This is a bounded sample, not all Solana swaps or a continuous price series per mint. Timestamps are local receipt or storage times, not blockchain execution times. The recorder does not run inference. Missing quotes are null. Never assume that a missing price implies a loss or that a listed price is executable.

The database holds batches for about 48 hours while running. Only the first 80 deduplicated stream events per flush are archived. Overflow is counted. An interruption may lose the current unflushed batch. Older rows are pruned on successful writes. Provider errors, service maintenance, IP blocks, resource limits or exhausted account quotas can interrupt collection. At 10 s per flush the target is about 8,640 batch inserts/day plus pruning, alarms and platform overhead. Monitor actual storage and usage in Cloudflare. Do not enable a paid plan automatically.

## Longitudinal sample (V8)

The first distinct eligible creation after a two-minute cooldown is pinned for two hours. Selection uses reception time. Up to 60 mints are pinned at once. Each DEX request prioritizes a rotating group of up to ten pinned mints and fills remaining slots from the general queue. At the target cadence each pin gets an attempt about once a minute. This does not guarantee quotes or capture every launch. The worker persists queue order, open window, retry deadlines, and cumulative stream overflow with each flush. On upgrade, old raw batches remain readable. Historical creations do not retroactively enter the cohort.

The most recent cohort admission also receives a priority request during the first two minutes and at ages 680–720 seconds. The collector reuses the 30-mint request budget. The `early` array retains returned points for ages 0–120 and 690–720 seconds, bounded at 256 points per window. The `droppedEvents` counter includes overflow of that array. Receipt time is when the combined batch is recorded. Network and indexing delays can dominate the timing. See [the early coverage audit](../docs/learning.md#early-coverage).

The authenticated `/history?after=0` route returns up to 60 finalized five-minute windows of `qf-cohort/1` NDJSON. Use the exclusive `X-Next-Cursor` (end time in milliseconds). Each point holds the last returned observation for that window, including null quotes, and its receipt time. If no request returned for a pin, receipt is null. A skipped window remains a gap. Check `failedRounds`, `droppedEvents`, `/health` and per-point age. Unpriced launches are retained for diagnosing selection bias. A missing quote or exit is unknown. A pool change breaks the time series.

Completed windows have a 14-day retention target, pruned on successful writes, independently of the 48-hour raw feed. Keep private exports for longer studies. Checkpointing adds a SQL update on each successful flush plus a compact row at each window boundary. Check account limits and disk usage before enabling, monitor them afterwards, and review provider terms. Nothing here provisions a Worker or incurs a subscription by itself.

## Local checks

From the repository root, run `node --test tests/*.test.mjs`, then `npx wrangler@4.177.0 deploy --dry-run --config cloud/wrangler.jsonc`. For local development use an ignored cloud/.dev.vars file and Wrangler dev on loopback. No credential belongs in the deployed assets directory.

References: [PumpPortal](https://pumpportal.fun/data-api/real-time/), [DEX Screener](https://docs.dexscreener.com/api/reference), [GeckoTerminal](https://api.geckoterminal.com/docs/index.html), [Cloudflare limits](https://developers.cloudflare.com/durable-objects/platform/pricing/).
