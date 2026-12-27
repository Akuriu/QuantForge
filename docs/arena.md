# QuantForge V20 · historical strategy comparison

AI-assisted research extension for [V19](playback.md). All executions are simulations. The inputs describe two historical samples of migrated Solana pools. Nothing in this study measures the profits of a third-party bot or identifies the owners of addresses.

## Public design references

- [Trojan copy settings](https://docs.trojanonsolana.com/telegram-bot-user-guide/copy-trading-crypto) motivated testing prior participant behavior. [Axiom](https://axiom.trade/blog/solana-token-risk-checks-before-trading) describes liquidity and concentration checks. QuantForge measures recent net purchasing flows, which do not establish holder balances, insider identity or actual wallet returns.
- [Hummingbot position management](https://hummingbot.org/strategies/v2-strategies/executors/positionexecutor/) and [Trojan limit orders](https://docs.trojanonsolana.com/telegram-bot-user-guide/crypto-limit-orders) motivated timed and state-dependent exits. All thresholds and settlement rules below are local assumptions.
- [FreqAI outlier handling](https://www.freqtrade.io/en/stable/freqai-feature-engineering/) informed the novelty screen. QuantForge uses a local approximation with a sample of reference points. [Freqtrade protections](https://www.freqtrade.io/en/stable/plugins/) informed the option to abstain after poor observed outcomes.
- [Mongardini and Mei, USENIX Security 2026](https://www.usenix.org/conference/usenixsecurity26/presentation/mongardini) discuss potential artificial growth in memecoins. Recorded flows can be misleading. No classification of fraud is attempted.

No proprietary trading history, third-party bot binaries or copied strategies are required. No passphrase, signing code, trading service or API key is involved.

## Reproduction

From an integrated checkout with the V19 research files and a new output directory, run the prepared data using Node.js. The Python step is optional and rebuilds the prepared inputs using the pinned sources in [V13](strategy.md) and [V18](v18.md).

```sh
python -m research.arena --october datasets/tape --summer datasets/pump --out markets.json
node research/contest.mjs markets.json results-v20
node --test tests/arena.test.mjs tests/playback.test.mjs
python -m unittest discover -s tests -p test_arena.py
```

The enriched V19 tape retains the original inputs and stores extra_names, extra feature rows and barriers. Each barrier row contains time, observation index, cost index, proceeds, entry flag and reason. A reason names the trigger. The actual delayed fill can lose money even when a profit threshold triggers. A missing exit consumes a slot indefinitely and has zero estimated recovery. The reasons and proceeds are only read at settlement.

Arena.advance(t) steps all simulated accounts through UTC second t. Arena.export() returns qf-arena/1 with the as-of model coefficients, normalization, thresholds, reference anchors, forecasts, training history, time series, fills and account balances. The pilot has an expert window instead of its own regression. Results use the original V19 integer units. Drawdown is the largest decline from a prior peak of cumulative settled proceeds net of debits and blocked stakes, divided by initial capital. It excludes unresolved pending requests. Costs, risk limits and training delays follow V19. No speed setting changes event order.

## Trials

Each independent ridge fit uses only earlier matured examples. Original, enriched and enriched-with-barriers fits share the same schedule. There are 33 time points in October, including one after decisions end, and 12 in summer. The two samples never share coefficients, state or money.

1. **v19** reproduces the adaptive control exactly. Its fixed exits are 120 seconds after the decision in October and 600 seconds in summer.
2. **crowd** trains on enriched inputs. In October, compute each anonymized address's positive net SOL buying before 30 seconds, excluding known creator and payer trades. Add breadth, top-three flow share, a concentration index and the fraction with at least three eligible matured observations. For these returning participants, compute the historical mean effect of a hypothetical stressed entry relative to the global mean, with eight prior observations of shrinkage. Include an equal-weight and flow-weight average with zero contribution from unknown histories. Each earlier pool contributes once per participant and only after the entire 180-second outcome window. In summer, only price, liquidity and activity interactions are available.
3. **familiar** keeps V19 signals within a distance threshold. In normalized, clipped training space use up to 64 evenly spaced observations as anchors. Exclude self matches and take the 95th percentile of training nearest squared distances by nearest rank. Rebuild on every refit.
4. **exits** retains V19 forecasts and tests four additional triggers before timeout. Exit at a decline of 15%, a gain of 30%, a 12% reversal after reaching 20%, or half initial depth. Monitor estimated net proceeds on the first observation per later second in October and quoted prices in summer. Delay execution after every trigger. Reapply liquidity, slippage, missing exit and fee assumptions.
5. **blend** was the initial main hypothesis. Require both the familiar screen on V19 and the enriched model's top quartile prediction on stressed barrier outcomes. Execute with dynamic exits.
6. **guard** requires at least 20 matured hypothetical stressed blend entries and a strictly positive outcome without the biggest gain over the last 40. It abstained entirely in both samples.
7. **pilot** was added after the initial six-arm results were reviewed. On each decision it compares the first five policies over the latest 100 fully matured evaluation opportunities. A policy requires at least ten hypothetical stressed fills. Cap each gain at one stake, remove the largest positive return and require a positive sum. Skipped signals and rejected entries contribute zero. The first highest-scoring eligible policy determines whether to simulate an entry and which exit to use. No eligible policy means abstention. Hypothetical comparisons ignore capacity, while the actual pilot simulation enforces it. The ranking never reads future outcomes.

## Interpretation

| Arm | October | October stress | Summer | Summer stress |
|---|---:|---:|---:|---:|
| v19 | +4.24% | +2.23% | −14.10% | −15.09% |
| crowd | −0.58% | −1.49% | −12.83% | −14.52% |
| familiar | +2.03% | +1.82% | −7.31% | −12.87% |
| exits | +0.84% | −1.95% | −11.07% | −14.07% |
| blend | −2.07% | −2.27% | −5.74% | −7.63% |
| guard | 0 trades | 0 trades | 0 trades | 0 trades |
| pilot | +1.04% | +0.51% | −0.91% | −1.15% |

The pilot closed nine positions in each sample under standard costs. Removing its best October gain gives −0.41%. The summer decline is smaller in part because exposure is far lower. There are no independent new dates here, both archives were already explored, and the pilot is a follow-up hypothesis. Never combine these returns. Keep V19 as a control and collect an untouched chronological sample before a performance decision.

Credit to pumpdata.fun, [Pump.fun historical trades dataset](https://huggingface.co/datasets/pumpdatafun/pump-fun-trades-sample/tree/235e51a2b7541e9da45a6c4ea970b76a7d4040af), 15 October 2026, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Credit to Slink Dev (slink21taken), [PumpFun Launch Corpus](https://huggingface.co/datasets/Slinky21/Pumpfun_Memecoin_Corpus/tree/13bec2bf3089d56d50c35e602616d1b993bb37f5), 2026. Its card cites CC BY 4.0 and metadata lists MIT. Check permission before redistributing source records. Both archives were filtered and transformed into features and hypothetical scenarios. No raw address fields or source records are included.
