# QuantForge V13 · launch monitoring and paper exits

**Research decision.** Keep the execution policy in abstention. Investigate the launch monitor with new data. No order routing, subscriptions, deployment, wallet, real-time guarantees or modifications to the V12 replay.

## Two different questions

1. After a launch's first completed minute, which tokens warrant another observation? The target is a **recorded graduation in the next 30 minutes**. The first minute ends at 60 seconds. The decision waits another five seconds. The archive has no receipt timestamps, so timeliness is an assumption. Do not equate graduation with a rise in price.
2. After an observed migration, can a hypothetical position exit with proceeds net of costs? This requires a separate study. A [USENIX Security 2026 study](https://www.usenix.org/conference/usenixsecurity26/presentation/mongardini) documents how manipulation can inflate visible activity and prices. Neither turnover nor a snapshot guarantees exit capacity.

## Data and reproduction

Credit to Slink Dev (slink21taken), [PumpFun Launch Corpus, 2026](https://huggingface.co/datasets/Slinky21/Pumpfun_Memecoin_Corpus/tree/13bec2bf3089d56d50c35e602616d1b993bb37f5). The card text specifies [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) while metadata lists MIT. Check permission before redistributing source records. These experiments filter and transform four tables into aggregate comparisons and fitted parameters. No raw records are bundled. The archive has [documented quality issues](https://huggingface.co/datasets/Slinky21/Pumpfun_Memecoin_Corpus/blob/main/KNOWN_ISSUES.md). Only use this pinned revision. Data quality and completeness have not been independently established.

Python 3.12, NumPy 2.3.5, scikit-learn 1.8.0 and PyArrow 25.0.1 were used. PyArrow is optional and reads batches without executing the dataset's scripts. Run from the repository root in a virtual environment. The two programs check input SHA-256 values before parsing. Each expects a new output directory. Downloads total about 875 MB. The training scripts run offline.

```sh
python -m pip install -r research/requirements-pumpswap.txt
mkdir -p datasets/pump
base=https://huggingface.co/datasets/Slinky21/Pumpfun_Memecoin_Corpus/resolve/13bec2bf3089d56d50c35e602616d1b993bb37f5
for name in tokens snapshots migrations postgard_snapshots
do
  curl --fail --location --proto '=https' --proto-redir '=https' "$base/$name.parquet" -o "datasets/pump/$name.parquet" || exit 1
done
python -m research.pumpswap --input datasets/pump --out reports/migration
python -m research.watch --input datasets/pump --out reports/monitor --paper
python -m unittest discover -s tests -p 'test_*.py'
```

The example download loop uses a POSIX shell. Remove `--paper` to fit the monitor with just the first two files. `evaluation.json` includes cohort counts, costs, metrics and omissions. Keep `journal.jsonl` and `alerts.jsonl` private. The simulation journal records requests before capacity limits and counterfactual outcomes. It is not a fill history. The alert log is the union of both models' flagged observations.

### Score a compatible offline capture

```sh
python -m research.priority --model reports/monitor/forest.json --capture datasets/first-minute.jsonl
```

Only the standard Python library is needed for scoring. The output ranks records for further observation. It never schedules a trade. Input must contain one object per line, up to 10,000 unique launches and 8 MB total. A fictional example follows.

```json
{"mint":"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","detected_us":1790000000000000,"received_us":1790000063000000,"bucket_start_us":1790000000000000,"bucket_seconds":60,"buys":60,"sells":41,"open_sol":3e-8,"high_sol":4e-8,"close_sol":3.8e-8,"graduated_by_decision":false}
```

Use a complete first minute aligned to the recorded detection, SOL per token, timestamps in UTC microseconds, and migration state known by +65 seconds. Late or premature candles are skipped. The V12 five-minute recorder is incompatible. Do not resample it into fabricated first minutes. The risk policy in `research.strategy.decide` is separate and accepts an exported `model.json`, a decision timestamp and same-mint observations in the units defined by `Quote`. The models are JSON, never executable pickles.

## Chronology and exclusions

Training ends before July 7, 2026 UTC. Validation spans July 7–9. The last evaluation starts July 10 and runs to the end of the archive on July 14 with major gaps. Purge any earlier label window touching a split. One decision per mint in each study. No refitting on the last period. Future outcomes appear in evaluation only. The exploratory forest and linked replay were added **after** the linear results on this period were visible. A new period is required for independent confirmation.

- 798,430 launches, 26,934,864 opening and subsequent buckets. Take only the first matching mint and start time with duration exactly 60 seconds. Skip 2,391 already graduated, 1,486 flagged for suspect concentration by the source, 35,435 missing the first minute, 253,591 inactive and 16,717 incomplete or inconsistent. Exclude 7,869 windows crossing detection gaps longer than ten minutes, 875 crossing splits and 576 right-censored. Gaps are an archive coverage filter for evaluation only. The retrospective source flag and missing candles limit generalization. A missing graduation record in a retained window is treated as no recorded event. Smaller outages and delayed labels can remain.
- The six watch inputs are log buy and sell counts, buy share, log closing price in SOL, log close/open and log close/high. No outcome labels, future entry fields, holder identities, curve percentages or SOL flows are used as predictors. Standardize the linear inputs on training only and clip at five standard deviations. The logistic model uses C = 0.1. The exploratory random forest uses 32 trees of depth at most seven with at least 40 samples per leaf. It fits July 4–6 only, after the documented collection interruption. Both the estimator and training window changed, so their effects cannot be separated.
- Each alert threshold uses the 99th percentile of its own validation scores. Counts can drift in later periods. The top 500 comparison instead ranks the entire last period with chronological tie breaking. It is a retrospective equal-budget diagnostic. No future rank is used to trigger alerts. Average precision summarizes performance across thresholds.
- Of 1,392,133 downstream snapshots, 50,878 complete PumpSwap snapshots fall within the first 870 seconds. Match on mint and actual snapshot pair. Ignore the migration table's pool address, which can be a placeholder. Require two observations 30–90 seconds apart, latest at most 90 seconds old, one consistent pair, changing data, both buy and sell activity, and at least $5,000 of reported pool liquidity at decision. Among 5,701 migrations, 1,928 lacked early history, 2,125 failed liquidity, five were stale and one was unchanged. Of 1,642 eligible cases, 752 were assigned to training, 498 to validation, 389 to the last period and three purged. Only 732 training entries filled.

## Measured watch performance

| Method | Evaluation alerts | Recorded in 30 min | Precision | Recall | Average precision | Matches among top 500 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Transaction count | 512 | 56 | 10.94% | 6.42% | 0.07086 | 55 |
| Logistic | 639 | 74 | 11.58% | 8.49% | 0.07046 | 61 |
| Recent forest, exploratory | 564 | 109 | 19.33% | 12.50% | 0.11463 | 97 |

The last period contains 46,415 eligible launches and 872 recorded graduations. The forest misses 763 and raises 455 unmatched alerts. Among matches the median simulated lead is 228.74 seconds. Precision fell from 26.87% in validation. The overall training set contains 379,478 examples with only 574 positives. The recent subset contains 35,251 with 531 positives. Label prevalence varies sharply. Treat scores as ranking aids. No calibrated probabilities or live performance are implied.

## Post-migration replay

At +180 seconds observe price and liquidity changes, log liquidity, turnover, log trade count, buy share, changes in counts and volume, age and gap. Fit ridge regression (alpha 40) to capped net returns and logistic regression (C 0.1) to losses of at least 20% including unresolved sales. Standardize on training and clip at four standard deviations. Cap upside at 50% **only for regression**. Rank by predicted capped return less a quarter of downside probability. A candidate requires the upper training quintile, positive predicted capped return and downside risk at or below training prevalence.

Reserve $10 from $1,000 virtual capital at decision. Three slots include reservations and unresolved holdings. Pause new entries while realized losses for that UTC day reach $30. This is not a guaranteed loss cap. A first eligible observation between two and 90 seconds after a request supplies a price proxy. Reject a changed pair or inadequate entry activity. Fixed sales are scheduled ten minutes after the decision. Guarded exits also trigger on a halving of reported liquidity, a 15% loss or a 12% retreat from a peak at least 20% above entry. Each trigger waits for another observation. Missing sale, changed pair, reported liquidity below $1,000 or absent sell activity can leave a holding open.

Prices truncate to trillionths of a dollar, volume and liquidity to cents. For all-in cost f per side, floor cents once on sale using debit × exit price × (1 − f) / (entry price × (1 + f)). Costs are assumptions. Quotes can be stale or impossible to fill. No pool reserves, priority fees or transaction-level fills are reconstructed. Open holdings retain a slot and no sale proceeds. The zero-recovery comparison charges their entire cost. The realized column excludes them. Removing the best fill is a contribution diagnostic without rerunning subsequent choices.

The independent post-migration gate requires 30 validation fills on at least three UTC days, no unresolved exits and positive stress P&L with and without the best fill. **Rejected.** Only five candidates filled across two days. At 2% cost per side they returned +$0.60, falling to −$3.13 without the best fill. The frozen policy therefore requested zero positions in the last period. Downside Brier score was 0.23666 versus 0.23861 for the training prevalence on 378 eligible fills. This small difference does not establish an economic advantage.

### Exploratory follow-up of watch alerts

Match on mint with a later recorded migration inside the 30-minute horizon and an eligible post-migration observation sequence. The join uses timestamps and scores, never the watch label. Only 67 of 564 alerts link to an eligible replay. Two entries in each scenario were rejected. Daily pauses explain the remaining skipped requests. This diagnostic deliberately bypasses the rejected entry model to isolate the watch hypothesis.

| Scenario | Fills | Unresolved | Realized | Zero recovery | Without best |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fixed, 0.5% per side | 61 | 1 | −$2.14 | −$12.14 | −$95.96 |
| Guarded, 0.5% per side | 55 | 0 | −$31.84 | −$31.84 | −$48.22 |
| Fixed, 2% per side | 59 | 1 | −$14.13 | −$24.13 | −$105.18 |
| Guarded, 2% per side | 55 | 0 | −$47.09 | −$47.09 | −$62.69 |

The forest improved retrospective prioritization in this sample. Both follow-up rules lost virtual money. Keep the models frozen and collect independent, timestamped first-minute data before comparing again. The shared calendar and frequent outages make the effective sample smaller than the row count suggests.
