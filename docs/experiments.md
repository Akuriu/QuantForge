# Experiment protocol

## Contracts

The binary drives `quantforge_core::market::Session` with a start record and individually validated events. Each successful push consumes the previous state. Queries expose virtual cash, reservations, units, pending orders and the latest journal state. Finishing exports the prefix with pending orders intact. The [underlying contracts](engine.md) still govern fixed and chronological replays. The root library keeps the original imports.

`tape` emits one UTF-8 `qf-tape/1` object. The reader accepts a regular file up to 1 MiB with `synthetic: true` and 1–1,500 ticks across at most 16 assets. Each asset ID uses 1–24 uppercase ASCII letters, digits or underscores. File order breaks time ties between assets. Repeated asset times and backwards time are invalid. No fields outside the typed contract are accepted.

| Tick field | Unit and meaning |
| --- | --- |
| received_ms | Integer milliseconds on the virtual clock, at most 2⁵³ − 1 |
| asset | Unique synthetic instrument ID, independent of public symbols |
| price_micros | Positive micro-USD per token, up to 10¹², or null for a gap |
| depth_atoms | Available hundredths of a token, integer up to 2⁵³ − 1 or null |
| volume_usd | Interval volume in whole USD, integer up to 2⁵³ − 1 or null |
| closed | Explicit unavailable market. Requires absent price and absent or zero depth |

`qf-comparison/1` contains the normalized input, effective policy, engine and strategy versions, per-strategy chronological journals, signals, equity curves and attribution. The digest hashes compact typed JSON with SHA-256. The experiment ID also commits to the policy, ordered strategy names and package version. Retain the source revision alongside the report. Two unreleased edits sharing a version may have the same identifier. Monetary output fields ending in `_minor` in results are decimal strings in cents. Policy integers fit the safe JS range. The charts convert values to floating point only for drawing.

## Decision and execution

One independent portfolio per policy and strategy, no shared liquidity between experiments. Each tick first settles eligible earlier intentions on the same asset. The strategy then sees only current and earlier observations. A new order needs a later observation meeting latency and the 90-second expiry. A 60-second tape cannot resolve a 1-second fill time. A fixed full-order model requires sufficient depth. It makes no AMM curve or route assumptions. The core separately supports partial depth for market JSONL.

The 16 KiB TOML policy in [config/demo.toml](../config/demo.toml) sets initial capital in cents (up to 10⁹), per-asset budget, fees, slippage, latency in milliseconds, seed, exit, horizon in minutes, position and drawdown limits. A buy reserves the budget including costs. Before an entry the driver checks price, positive depth, pending orders, active positions, running maximum drawdown and unreserved cash. It allows one attempted buy per asset. An exit never requires a new entry. A failed or expired buy cannot be silently retried by another signal.

| Strategy v1 | Signal at an eligible observation |
| --- | --- |
| NoTrade | Always abstain |
| BuyAndHold | First eligible observation |
| RandomSeeded | First SHA-256 byte below 32 for the concatenation of little-endian u64 seed, little-endian u64 reception time and asset bytes |
| Momentum | Three-minute rate of change at least 1,000 basis points |
| VolumeBreakout | Current volume at least three times the previous three observations' mean |

The three-minute window requires consecutive prices at one-minute intervals. A gap resets it. Calculations take constant time per feature using the bounded tape. ROC is 10,000 × (current − oldest) / oldest, truncated toward zero. SMA is the last three prices' arithmetic mean in micro-USD after warm-up. Realized volatility is the square root of the sum of three squared natural log price ratios, unannualized. Relative volume uses a separate volume window and is undefined for missing inputs or a zero reference. Volume overlap, time irregularity and selection effects limit interpretation.

Exit variants share the same entry rules. Hold keeps the position. Timed requests a sale at the first opportunity at or after the horizon from the fill. Staged requests half the atoms rounded up at half the horizon rounded down, then the remainder at the horizon. Stop also exits on a decline of at least 20% from the entry observation. Pending orders still require an eligible later quote. A horizon at the final tick does not force a sale.

## Valuation

Multiplying atoms by price ticks and dividing by 10⁶ gives cents before rounding. Purchases round gross costs up, sales round proceeds down, fees round up. A marked holding uses its last price including a stale mark. Estimated liquidation tests a hypothetical full sale against the latest depth only, within 75 seconds. It deducts adverse slippage and exit fees. Each estimate independently assumes the displayed depth is available again. It cannot guarantee a second fill after a trade or model future liquidity during latency.

- Net result equals cash including reservations plus estimated net exits minus initial capital. A blocked position stays open and contributes zero proceeds.
- Realized P&L comes from the ledger. Unrealized P&L equals marked holdings minus remaining cost basis. The last mark can overstate exit proceeds. Paid fees exclude hypothetical exits.
- Drawdown is the running peak minus liquidation divided by the peak, rounded up to basis points. The report records its maximum.
- Per-asset attribution equals realized P&L plus estimated proceeds minus remaining basis. The sum must equal net P&L. Subtract the largest positive contribution to measure fragility while holding all other fills fixed. Alphabetical order breaks ties. This is a sensitivity calculation without capital reallocation.

## Early detection

`research` emits `qf-study/1`. Freeze the population at one candidate per asset. Use the first four consecutive minute prices for the signal at index 3. The next H minutes are only for labeling. H defaults to 10. Missing history, missing future prices without explicit closure, irregular cadence or incomplete follow-up exclude that candidate from classification. Report the reason and preserve it in the initial population. A reported closure is retained with no invented price. The horizon state describes the final observation.

For each multiple in 2, 5, 10, 50, 100, 1,000 and 10,000, a hit means a later price at least that multiple of the decision price. `first_hit_ms` follows that order and measures elapsed time. MFE and MAE are the greatest rise and decline from the decision price including the initial zero move. Both use quoted prices and ignore missing marks. Neither indicates possible execution. Price drawdown uses the running quoted peak. Exit depth is reported separately.

For true or false positives and negatives, precision = TP/(TP+FP), recall = TP/(TP+FN), F1 = 2TP/(2TP+FP+FN), false positive rate = FP/(TN+FP), false negative rate = FN/(TP+FN). Lift divides precision by the evaluated base rate. Undefined ratios are null. The descriptive Wilson interval uses z = 1.959964 and half-width z√(p(1−p)/n + z²/(4n²))/(1+z²/n) around (p+z²/(2n))/(1+z²/n). Independence and representative sampling are unverified. These intervals cannot validate synthetic predictions. Four exit policies and a zero-cost rerun of the original exit show cost sensitivity. Zero costs can change quantities and subsequent decisions.

## CLI and checkpoints

Exit codes are 0 for success, 1 for a valid comparison mismatch, 2 for invalid input or operation and 3 for file I/O errors. Clap formats command syntax failures. Only FX-01 and FX-02 have packaged independently calculated fixed-fill references. FX-03 through FX-12 have behavioral checks. The later checks use controlled input variants and test invariants without adding normative financial figures.

The local SQLite database uses transactional migrations, WAL, full synchronous writes and a 16,384-page ceiling on the main file. A WAL can require additional space. Version 1 stores observations and provider admission state. Version 2 adds named paper checkpoints. Each command acquires an immediate transaction and deterministically replays a bounded prefix. The checksum covers engine version, name, cursor, state and immutable tape and policy. It detects accidental changes and provides no authentication against an attacker able to rewrite the database. Restart at the last committed cursor. Advancing twice to the same absolute target has the same financial result. This approach trades replay CPU for a small durable state. Retain only trusted, local database files.
