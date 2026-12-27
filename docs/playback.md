# QuantForge V19 · accelerated historical learning

The offline player fits a regression during historical playback. It compares an expanding training window with a control frozen after the first fit. All balances, fills and decisions are simulated. No live data or external services are required to run the prepared experiment.

## Running it

Open the standalone HTML in a browser with JavaScript enabled. The initial result is a fresh batch replay. Replay starts at the first fit. Seek to the start to see the warm-up. Pausing, stepping to the next fit and changing speed affect the virtual clock. Hiding the page pauses it. Seeking backwards creates a clean state and processes the prefix again. Export saves the current two models, training times, forecasts and four account summaries. Reloading starts a new experiment. No state persists across runs.

From the project root, a modern Node installation suffices for the prepared data. Specify a new output directory.

```sh
node research/auto.mjs markets.json results-v19
node --test tests/playback.test.mjs
```

To rebuild the inputs, prepare the V13 snapshots under datasets/pump and the V18 trade tape under datasets/tape as described in [strategy.md](strategy.md) and [v18.md](v18.md). The optional Python dependencies are unchanged. Use new paths for outputs.

```sh
python -m research.playback --october datasets/tape --summer datasets/pump --out markets.json
python -m research.render_playback markets.json player.html
```

## Experiment design

| Assumption | October trades | Summer snapshots |
|---|---|---|
| Source time UTC, 2026 | 15 October | 9 June to 14 July at 15:27:46 |
| Population and eligible observations | 1,067 and 473 | 5,701 and 1,640 |
| Evaluation starts | 15 October at 08:00 | 1 July at 00:00 |
| First training size | 178 | 349 |
| Decision after migration | 30 s, 16 inputs plus V18 screen | 180 s, 10 inputs |
| Scheduled exit after decision | 120 s | 600 s |
| Outcome embargo after decision | 180 s inclusive | 690 s inclusive |
| Update opportunity | Every 30 minutes | Daily at midnight |
| Capital and ledger unit | 1 SOL, lamports | 1,000 USD, cents |
| Daily realized loss limit | 6 stakes | 3 stakes |
| Standard, then stressed frictions per side | 2 s and 30 bps, then 8 s and 150 bps | 50 then 200 bps, 2 s minimum delay |

The historical observations are third-party records. Execution assumptions differ. October uses the V18 reserve approximation, integer flooring, a pool fee of at least 125 bps and fixed costs of 15,000 or 75,000 lamports per side. The original purges at eight-hour boundaries are kept. Summer uses the next qualifying V13 quote, up to 90 seconds of waiting, and floors net proceeds once in cents. Microsecond timestamps are rounded up to whole seconds for replay. Quoted liquidity is an imperfect proxy for exit capacity. These assumptions cannot recreate exact fills.

The qf-replay/1 input stores signals as [decision time, feature vector, screen pass] and settlements as [time, signal index, cost scenario, proceeds, entered]. Scenario 0 is standard, 1 is stress. Outcomes are simulated in preprocessing and kept apart from the decision features. Proceeds are null for an unavailable exit. A rejected entry releases its reservation. An unavailable exit keeps its slot and has zero estimated recovery. Each account reserves 1% of its initial capital per request, allows three occupied slots and stops new requests on reaching the daily realized loss limit. Open pending requests are excluded from the performance line. Removing the best gain is an arithmetic sensitivity check.

At a timestamp the engine processes all settlements, releases matured labels, fits if due and then handles decisions. A training row requires a hypothetical stressed entry and a full embargo ending strictly before the fit. This includes markets the model skipped. No fitted model is available until at least 60 examples have matured. Each fit reuses the full eligible history once and skips unchanged samples. The response is the stressed return on stake capped above at 1, less 0.25 for returns at or below −20%. Unresolved positions use a full stake loss for this target. Only training data set the mean, scale and upper-quartile score threshold. Standardized inputs are clipped to ±3. Ridge regression uses an unpenalized intercept and penalty 50. The threshold ranks observations by score. The control retains the original coefficients, scaling and threshold. Both models see the same opportunities and have separate accounts for each cost scenario.

## Findings and limits

| Period | Forecast pairs | Fits | Adaptive | Frozen | Adaptive stressed | Frozen stressed |
|---|---:|---:|---:|---:|---:|---:|
| October | 292 | 33 | +4.24% | +1.14% | +2.23% | +0.70% |
| Summer | 1,281 | 12 | −14.10% | −28.88% | −15.09% | −30.21% |

The October closing fit uses 467 observations at midnight and makes no further decisions. The last summer fit uses 1,522 observations. A further 78 labels mature before the end. Three unresolved summer positions eventually prevent any further entries. Under stress, removing the best October gain leaves −0.36%. Both archives influenced earlier research, including the choice of the October timing rule. This is exploratory reuse with chronological fitting. It cannot establish independent future performance. Never pool these returns or interpret the speed setting as additional evidence.

The packaged runs matched a separate scikit-learn calculation of all 1,573 paired scores within 1e-10, identical decision flags, and cash and blocked balances from the V13 and V18 accounting routines. Processing either tape in all eight clock increments produced the same exports as batch replay.

## Credits

- pumpdata.fun, [Pump.fun historical trades dataset](https://huggingface.co/datasets/pumpdatafun/pump-fun-trades-sample/tree/235e51a2b7541e9da45a6c4ea970b76a7d4040af), [archive](https://pumpdata.fun/pump-fun-bulk-data), 15 October 2026, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Slink Dev (slink21taken), [PumpFun Launch Corpus](https://huggingface.co/datasets/Slinky21/Pumpfun_Memecoin_Corpus/tree/13bec2bf3089d56d50c35e602616d1b993bb37f5), 2026. The description cites CC BY 4.0 and the metadata lists MIT. Check permission before redistributing source records.

Both sources were filtered, aggregated, stripped of address fields and transformed into features and hypothetical execution scenarios. Raw records are excluded. Data completeness and receipt times have no independent verification. This extension was developed with AI assistance.
