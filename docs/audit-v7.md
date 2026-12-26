# V7 engineering audit

Audit date: 2026-12-26. Base: cloud/v5 at `9b0a54f13e1f6e3aada46f9721d755eb7372b70f`. Scope: repository contents, local reproducibility, static distribution and browser regressions. This is an AI-assisted engineering review, not an independent security audit.

## Findings and remediation

| Finding | Outcome |
| --- | --- |
| Default branch still contains initial Rust setup | V7 targets a separate branch from the V6 implementation; maintainer review and merge remain necessary. |
| Connected demo relies on provider availability | Added an isolated fictional mode and landing page; no synthetic fallback is silently mixed with live quotes. |
| Retry-After HTTP dates and already-cancelled fetches | Corrected request handling in the terminal. |
| No default browser validation for V6 features in CI | Added explicit browser and feed verification steps. |
| Unclear demo deployment and reproducibility | Added deterministic generation, source-controlled assets, release instructions and guide. |
| Incomplete market history, changing provider coverage | Remains open. Log gaps, reconcile feeds and preserve missing data before training or evaluating models. |
| Private recorder has not been deployed or verified continuously | Remains open. It is not part of the public demo. |

## Validation

- Rust stable 1.101.0: formatting, workspace check and strict Clippy passed after replacing a lazy boolean closure in the ratio helper. The zero-denominator case retains None. Workspace tests: 56 Rust tests plus 2 Rustdoc tests passed.
- Browser V6 regression: passed with controlled responses.
- V7 synthetic browser: passed for chart, 120 candles, 96 swaps, seven pools, signals, launches, watchlist, and 390px mobile layout; no HTTP or WebSocket requests observed.
- Feed unit suite: 4 passed.
- Fixture integrity: 13 SHA-256 files verified.
- Generated HTML is built from checked-in application assets; no private data is bundled.

No external live-feed availability or production latency is established by these checks.

## Adoption evidence

GitHub API snapshot at audit time: public Apache-2.0 repository, 0 stars, 0 forks and 0 subscribers. These are point-in-time repository counters, not user/download/usage statistics. No external usage, user testimonials, deployment uptime or community adoption has been verified.

## Residual risk

Provider outages, quota changes, delayed and incomplete data, misleading token metadata, browser storage loss and unverified executable liquidity. No credentials or real orders are required. Follow the security policy and provider terms. Treat any signal as research output; actual market performance is unproven.
