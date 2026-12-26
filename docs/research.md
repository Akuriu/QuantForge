# Data and research notes

Reviewed 2026-12-26. These sources informed design decisions. External measurements are separate from QuantForge results. Provider terms, coverage, quotas and charges can change. No data redistribution rights are assumed.

## Public sources

| Source | Evidence and limitations | Decision |
| --- | --- | --- |
| [DEX Screener API](https://docs.dexscreener.com/api/reference) and [terms](https://docs.dexscreener.com/api/api-terms-and-conditions) | Recent profiles and pair snapshots. A profile can reflect promotion. No per-field source clock or executable depth. Documented ceilings of 60 profile and 300 token requests per minute. Local requests succeeded without credentials. | Only integrated provider. Local research only. Review terms covering competing products and third-party access before reuse. No hosted proxy or redistribution. |
| [CoinGecko on-chain / GeckoTerminal](https://docs.coingecko.com/demo/reference/latest-pools-list) | New pools with DEX, quote and base identities. Unverified market cap can be missing. Demo credentials and plan-specific limits. A latest page cannot reconstruct an unbiased historical population. | Candidate second discovery feed. Verify paging, refresh, licensing and historical access before use. |
| [Jupiter Price](https://developers.jup.ag/docs/price) | Current USD pricing for up to 50 identifiers. Keyless access is limited to 0.5 requests per second according to the reviewed documentation. No historical interval parameter. | Potential price cross-check. A current price cannot establish an exit. |
| [Birdeye overview](https://docs.birdeye.so/reference/get-defi-token_overview) and [rate limits](https://docs.birdeye.so/docs/rate-limiting) | Token metrics behind an API key, account limits and endpoint entitlements. Availability of complete history and reuse terms for a selected plan remains unverified. | Deferred. No account or payment required for this application. |
| [Helius](https://www.helius.dev/pricing) | Credit- and plan-limited RPC with registration. Historical coverage, indexing delay and commercial terms need review per endpoint. | Deferred. No account or dependency. |
| [Solana RPC](https://solana.com/docs/rpc), [WebSocket](https://solana.com/docs/rpc/websocket) and [accounts](https://solana.com/docs/core/accounts) | Primary source for account structure, slots and commitment. Public endpoints have limits and may not provide complete historical state. | Future read-only validation must retain slot, provider and reception time. |

[Token programs](https://solana.com/docs/tokens), [authorities](https://solana.com/docs/tokens/basics/set-authority), [extensions](https://solana.com/docs/tokens/extensions) and [account reads](https://solana.com/docs/rpc/http/getmultipleaccounts) describe evidence needed for mint, freeze and transfer restrictions. No account attribution or authority check is inferred from pair metadata.

[Raydium CPMM](https://docs.raydium.io/products/cpmm/index), [Orca Whirlpools](https://github.com/orca-so/whirlpools), [Meteora](https://docs.meteora.ag/get-started) and [Pump program documentation](https://github.com/pump-fun/pump-public-docs/blob/main/docs/PUMP_PROGRAM_README.md) describe different pricing mechanisms and pool lifecycles. A pool change alone cannot establish a migration. Reserve ratios, concentrated liquidity, bins and bonding curves require different inputs. No protocol SDK or trading instruction is used.

## Observation and risk protocol

`scan` admits one collection per local database per minute. It uses two fixed HTTPS GET paths on api.dexscreener.com. The optional profile request selects up to ten unique Solana mints. Explicit requests skip discovery. The pairs endpoint is limited to those base mints. Validate 32-byte base58 addresses, numeric bounds, chain, market identity, source fields and future creation times. Drop unsafe symbols. Ignore links, descriptions and icons.

Each response is bounded at 1 MiB and 7 seconds per attempt. No proxy or redirects. Transport and server failures allow two retries after 1 and 2 seconds. HTTP 429 or Retry-After suspends further collection. The database gate respects a longer valid cooldown. Three consecutive provider failures increase the pause to at least five minutes. A warm cache only returns matching rows from the last successful batch. A mint absent from that batch can still have history via `inspect`.

`qf-scan/1` identifies DEX Screener and Solana. The primary key adds base mint, pool, DEX, quote and reception time. Identity ignores symbol. First observed mint and pool times are local minima. Inspect returns up to 256 most recent rows. Batches retain the first occurrence of a repeated identity. Pool creation is provider-reported. Missing data stays null. USD prices retain decimal text. Other USD metrics are analytical floating point values, excluded from accounting. Five-minute volume windows may overlap. No interpolation or inferred closures.

`evidence/1` uses review flags. Liquidity below USD 25,000, a decline of at least half since the preceding sample for the same pool, or five-minute volume at least three times positive liquidity triggers a flag. Reception age over 120 seconds or clock reversal also triggers review. These thresholds are hypotheses. Missing depth, authority, extension, concentration and source-time evidence stays explicit. A row with no flag is UNKNOWN. A flag does not establish fraud or wash trading. The report never permits execution. A generated HTML snapshot preserves the state at generation time.

`coverage` streams the local history in market and receipt order. It counts runs of priced observations spaced 45–90 seconds apart, screens for at least 4 + H points and reports gaps exceeding 90 seconds. This is a feasibility check, more permissive than the exact one-minute synthetic experiment. A real study still requires a prespecified sampling policy, missingness and delisting labels, depth, a chronological split with an embargo covering outcome overlap, walk-forward evaluation and a sealed final period. Until then, training and probability claims remain disabled.

## Methodological references

- [Barter](https://github.com/barter-rs/barter-rs), [ta](https://docs.rs/ta/latest/ta/) and [statrs](https://docs.rs/statrs/latest/statrs/statistics/trait.Median.html) informed the review of event-driven processing, indicators and descriptive statistics. The existing engine and short causal windows cover the current experiment.
- [Backtest overfitting](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2326253) motivates reporting every tested exit and the losing controls. Selecting a winning seed or horizon after evaluation would invalidate a holdout.
- [Precision and recall under imbalance](https://doi.org/10.1371/journal.pone.0118432) motivates explicit confusion counts and rare-event base rates. [NIST confidence intervals](https://itl.nist.gov/div898/handbook/prc/section2/prc241.htm) inform the descriptive interval. Correlated observations require additional uncertainty analysis.
- [DEX wash trading](https://arxiv.org/abs/2102.07001) and [SolRPDS](https://arxiv.org/abs/2504.07132) motivate separate evidence for activity, liquidity and disappearance. The studies do not validate our flags.
- [Automated exchange economies](https://www.andrew.cmu.edu/user/azj/files/Automated_Exchange_Economies_Oct2025.pdf) motivates treating the price curve and liquidity constraints separately. The current model uses explicit synthetic depth.
