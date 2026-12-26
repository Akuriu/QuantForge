# QuantForge V12 · research protocol

The learning package is optional. It cannot place orders. The terminal, private recorder and local learning environment operate independently. The [public experiment](https://quantforge-v7.ametysa-8506.chatgpt.site/demo/lab.html) uses generated observations only. The site keeps its original URL.

## Reproduce the experiment

Use the [synthetic workflow](../README.md#run-the-synthetic-learning-experiment). Python 3.12 and scikit-learn 1.8.0 were used for fitting. The downloader, dataset reader, JSON scorer and HTML renderer use the standard library. The fitting package is pinned. Numerical dependencies and platform rounding may vary. Record the source commit, input hashes, environment and output directories. Never publish provider data without verifying redistribution rights.

For a separate historical study, run the following from the repository root in the activated environment. Each output directory must be new.

```sh
python -m research fetch --out datasets/panel-a
python -m research coverage --source gecko-ohlcv --input datasets/panel-a
python -m research train --source gecko-ohlcv --input datasets/panel-a --out reports/panel-a
python -m research.report reports/panel-a/evaluation.json --out reports/panel-a/report.html
```

The optional GET collector freezes the V6 sidebar panel before download. This small, selected panel includes SOL and cannot represent new launches. For an independent panel, supply up to two saved GeckoTerminal Solana new-pools responses with `--discovery page1.json page2.json`. Pools are deduplicated in encounter order. The collector requests up to 1,000 five-minute USD candles per pool. Calls are spaced by at least ten seconds. An HTTP 429 stops collection. Honor the recorded cooldown and retry with `python -m research fetch --resume datasets/panel-a --out datasets/panel-b`. The previous directory is preserved. Keep all excluded and missing pools in the population record.

### Observation contracts

- GeckoTerminal candles use the interval end in UTC and the provider base address plus pool ID. The current unfinished bar is excluded according to download time. Scoring historical candles assumes that their final data was available at the close. Actual publication delay and later revisions are unknown.
- The [private recorder](../cloud/README.md) instead retains the last returned observation in each five-minute window. Drop missing prices, missing five-minute volume, quotes older than 90 seconds and incomplete history. Track receipt time and distinguish different pools and admissions. Quoted volume can overlap. Keep this experiment separate from OHLCV.
- All source data stays in ignored local directories. The downloadable linear scorer is JSON with features, means, scales, coefficients, training end and dataset digest. It does not evaluate arbitrary serialized Python objects. Fit the tree model again from the same input to reproduce the comparison.

To export a deployed recorder, enter only your own verified Worker hostname. The command prompts for the secret in a terminal and requests completed windows via authenticated HTTPS. A second invocation continues from the last complete line. If an interruption left an incomplete line, preserve a backup and recover the last complete page before continuing.

```sh
python -m research.history YOUR-WORKER.YOUR-SUBDOMAIN.workers.dev
python -m research coverage --source recorder-receipts --input .quantforge/history/YOUR-WORKER.YOUR-SUBDOMAIN.workers.dev.ndjson
```

Replace the example uppercase hostname with the exact lowercase hostname. For fitting, use the same path and source with `train` and a fresh `--out` directory. Missing historical windows cannot be recovered automatically.

## Prediction and evaluation

For each pool require 13 consecutive closes spaced exactly five minutes apart. Features are log returns over 1, 3, 6 and 12 steps, the root mean square of the 12 single-step returns, log(1 + volume) and its difference from log(1 + mean of 12 earlier volumes). No current symbol, future price, outcome label, launch ranking or wallet identifier enters the feature vector.

The outcome is 1 when the price at exactly +30 minutes is at least 1% above the current price. All six intervening observations must be present. Intraperiod highs do not count. A missing outcome stays unknown. The cohort can therefore suffer substantial selection bias, especially when disappearing assets cannot be followed.

Sort unique decision times across all series. Start consecutive evaluation windows at 50%, 65% and 80% of these times. Each fit uses only earlier rows whose outcomes end strictly before the next window begins. Evaluation also excludes any label reaching or crossing the end of its window. The final window is the chronological holdout. Never use these results to retune thresholds for the same holdout.

The baseline is the training fraction of positive outcomes. The first model uses training-only standardization and logistic regression (C=0.1). The challenger uses histogram gradient boosting with 60 iterations, 7 leaves, a 30-row minimum leaf size, learning rate 0.05, L2 penalty 1 and early stopping disabled. The alert threshold is 0.5. Report Brier score, log loss, calibration counts, precision and recall. Undefined ratios remain null. Additional results use one observation per series every 30 minutes, selected before checking its outcome. Shared market factors still create dependence.

The software requires at least 120 distinct decision times, 100 training examples, five examples per class in each fit and 20 resolved outcomes per evaluation window. These engineering checks catch degenerate inputs. They do not establish sufficient statistical power. No model is automatically promoted.

### Frozen observational scoring

```sh
python -m research shadow --model reports/panel-a/model.json --source gecko-ohlcv --input datasets/later --out reports/later
```

This batch mode scores eligible observations after the training cutoff with the compatible linear model. It logs available outcomes separately. For genuine prospective evidence, freeze the model and snapshot before outcomes arrive, save time-stamped forecasts and evaluate later. A retrospective run cannot prove live delivery. Keep panels and outcomes independent during replication.

### Early coverage

The regular one-hour lookback is too long for a two-minute launch decision. The recorder therefore retains priority samples separately. Run `python -m research.early PATH_TO_HISTORY --out reports/early.json` with an existing parent directory. For each admitted mint, compare the last priced sample at ages 0–30 seconds to the last at 90–120 seconds. Evaluate the 1% threshold at ages 690–720 seconds. Require the same pool throughout. Missing inputs, unresolved outcomes and market changes have distinct counters. Time starts at observed creation receipt. This is a feasibility study for a new model. No forecasts for that task are exposed.

## Execution boundaries

Only the built-in synthetic generator exports `qf-sim-score/1`. Its deliberately persistent artificial trends support repeatable testing. The Rust example accepts four fictional IDs, a fixed five-minute clock, price in micro-USD and a probability in millionths. The simulator never receives a label. A score of at least 0.5 schedules a virtual order with a maximum debit of $100, one second before the next observation. After one second of latency the next observation may fill it. A sale is scheduled for minute 30 after the signal. New entries stop six observations before the predeclared end. Pending orders and residual units remain visible.

The ledger starts with $1,000. It runs a no-trade control and two cost scenarios with artificial depth. Standard fees and slippage are each 25 basis points per side. Stress uses 100 basis points each. Run `cargo test --locked --example paper_model -j 2` to check chronology and rejection behavior. The ledger reports cash, direct fees and individual events. The report suppresses net change if a position or order remains open. These simulations do not measure market profitability.

## First local observation study · 26 December 2026

The original seven sidebar pools provided 6,002 raw five-minute candles. Four were unfinished, 74 warm-up rows were excluded, 3,307 failed historical continuity and 189 lacked full follow-up. There were 2,428 complete labels across five pool series. The normalized input digest was `87e67f14e4e010486bc0c26c400c24057ad53cf9d13b16932365cdc26dd00b1b`. This was a private snapshot. A new fetch will produce different data.

| Evaluation window | Training rows | Resolved | Positive | Baseline Brier | Logistic Brier | Boosted Brier |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Walk 1 | 1,233 | 391 | 8 | 0.024123 | 0.023277 | 0.022251 |
| Walk 2 | 1,640 | 333 | 2 | 0.009850 | 0.007621 | 0.010169 |
| Holdout | 1,985 | 431 | 0 | 0.003298 | 0.001034 | 0.000366 |

The last training outcome ended at 01:50 UTC on December 26. The holdout began at 01:55 UTC. Neither model produced an alert on the 431 resolved outcomes. The non-overlapping subset retained 74 resolved outcomes, also with zero positives. Recall cannot be estimated. A low Brier score in a window without positive outcomes does not demonstrate detection ability. New-launch performance and profitability remain unverified.

## New-pool coverage check

Two archived Solana discovery pages from 16:40 UTC supplied 40 distinct pool addresses before scoring. The collector stopped at a rate limit and resumed after a cooldown. All 40 responses were eventually received. They contained only 129 candles in total. The warm-up accounted for 123 rows and the six remaining candidates failed the one-hour continuity check. The frozen model could score **zero** observations. Performance on these launches cannot be estimated. The early coverage path exists to measure this shortfall on future launches. No broader market coverage is implied.

## Local verification

The V12 candidate passed 56 Rust workspace tests, two Rustdoc tests, two example tests, 13 Python tests and nine Node tests. Both Chromium suites passed. The Python-to-Rust fictional workflow regenerated the public report byte-for-byte. The Worker build passed a Wrangler dry run. Local checks covered the access challenge, allowed read-only requests, origin rejection and history pagination boundaries. The local emulator needed a loopback-only interface shim and fell back to placeholder Cloudflare request metadata. No deployment, sustained recording, public provider uptime or independent security audit is established by these checks.

The portable JSON linear scorer averaged a median of 5.419 microseconds per precomputed feature vector over 19 timed batches of 457 observations in the development container. This excludes acquisition, feature calculation, storage, and network delay. A single environment benchmark cannot establish operational latency.
