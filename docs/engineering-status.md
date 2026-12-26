# QuantForge V4 engineering status

## Application · 2026-12-26

Local AI-assisted development. Baseline on main at b06e95d included untracked engine work. No release, external acceptance or remote CI run.

| Milestone | Verified scope | Outstanding |
| --- | --- | --- |
| P0–P1 | Original 37 tests, two doctests and 13 fixture checksums preserved. Incremental core session, CLI demo, paired backtests and exports. | No execution on observed data. |
| P2–P3 | DEX Screener read-only adapter, SQLite WAL v2, watchlists, risk evidence, local histories and causal indicators. | Authority and holder evidence, second source, lifecycle verification. |
| P4 | Seven price thresholds, confusion counts, four exits, zero-cost control and contribution reconciliation. | Independent samples, chronological folds, uncertainty under dependence. |
| P5 | Five paper portfolios per named checkpoint. Interruption, tampering and concurrent absolute retries tested. | Live ingestion needs depth. Retention and restore tooling remain open. |
| P6 | Self-contained HTML with five offline views, optional saved scanner and WASM replay. Chromium checks at 1366 and 360 px. | Read-only snapshots. Backtest changes and paper control use the CLI. |
| P7–P8 | Coverage gate, independent Rust consumer, core package verification, offline checks and read-only CI definition. | Training disabled. Hosted CI and external review pending. |

The two local collections produced 20 observations, 10 mints and 11 distinct pools. Seven observations contain liquidity. Nine intervals exceeded 90 seconds. No pool met the 14-point screen. The next research milestone is prospective sampling of a declared population with explicit gaps and disappearance evidence. Do not select assets by their later outcomes.

Run `cargo run -- demo`, `cargo run -- research`, `cargo run -- coverage` or `cargo run -- dashboard`. See [commands](../README.md), [experiment rules](experiments.md), [provider review](research.md) and [dependency choices](../THIRD_PARTY_NOTICES.md). Generated reports and SQLite data stay outside Git.

## Current verification

The [local checks](../CONTRIBUTING.md) passed with two jobs, locked offline builds, 56 unit and integration tests plus two doctests in both profiles, strict Clippy including the WASM target, Rustdoc and all fixture checksums. FX-06 to FX-12 have qualitative regression checks. Only the two packaged fixed-fill cases have independently calculated reference reports. The normalized tape round trip and debug and release comparisons were byte-identical. An isolated source copy with an empty target directory and cached locked dependencies passed the same 56 tests and two doctests offline. The demo matched byte-for-byte and the default dashboard required no database. Node and Chromium each matched 35 native vectors. The optional module is 383,579 bytes. Its loader is 6,878 bytes. Combined gzip size is 117,571 bytes.

The advisory review used the public RustSec data locally. Updated rustls to 0.23.49, rustls-webpki to 0.103.17, webpki-roots to 1.0.12 and rusqlite to 0.44 with bundled SQLite 3.55. No full audit was performed. See [security boundaries](../SECURITY.md).

## Current measurements

Intel N150 on battery, Linux 7.4.0-2-cachyos, rustc 1.100.1, release, 7,648,008-byte binary. [Process measurements](../scripts/measure.py) include startup, parsing and output to /dev/null. One warm-up and seven samples. Small samples do not establish p95 or sustained throughput.

| Workload | Median wall | Median CPU | Slowest |
| --- | ---: | ---: | ---: |
| Five portfolios, 100 ticks, JSON | 15.37 ms | 14.85 ms | 15.65 ms |
| Five scenario comparisons, 100 ticks each | 43.55 ms | 43.10 ms | 51.56 ms |
| FX-03, five records | 1.70 ms | 1.50 ms | 2.76 ms |

Linux wait4 returned a 14,184 KiB high-water mark for each process series. This can include the launcher footprint. A separate 100,000-fill core test measured 4.56 ms median over three warm samples, 4.76 ms maximum and 17,136 KiB peak test process RSS. The 1,000-fill WASM check took 8.72 ms median in Node 26 and 3.60 ms in headless Chromium 159, three calls each and 2 MiB linear memory. Browser navigation to the 874,175-byte local snapshot took 252.8 ms once and 43.3 ms median over three warm reloads after one warm-up. These measure different workloads. Browser process RSS was not measured.

## Historical V3 baseline

Local, AI-assisted engineering by Codex on 2026-12-26. No external acceptance, publication or deployment is implied.

| Area | Evidence | Remaining work |
| --- | --- | --- |
| 01 accounting | Original eleven tests preserved, 6,680 bounded histories and fee cases, FX-01 and FX-02 | Maintainer documentation and first functional checks |
| 02 reusable library | Core crate, root re-export, [contracts](engine.md), bounded JSON and JSONL, four independent report checks | Maintainer CLI reader and error presentation |
| 03 WebAssembly | [Bindings](wasm.md), native and web exports matched on 35 vectors | Maintainer dashboard integration and deployment-path checks |
| 04 demonstration | Two fee-adjustable inputs and exportable evidence available | Maintainer interface, mobile checks and authorized publication |
| 05 independent engine | Eleven chronological tests including FX-03 through FX-05, explicit depth models and virtual time | Visual gap handling and end-to-end demonstration |
| Packaging | Local crate verification and isolated Rust linking check | Separate consumer project, clean-checkout CI and release review |

The later conformance suite, storage, providers and quantitative research are deferred. The fixed-fill comparator does not certify chronological results. A market observation supplies an explicit synthetic failure flag. No stochastic model, portfolio risk policy or real market adapter runs here.

### Original dependency decisions

Serde enforces typed object shapes. serde_json handles UTF-8 documents and deterministic serialization. sha2 computes the normalized fixed-fill digest. wasm-bindgen generates the JS and TypeScript boundary. Target-specific js-sys checks typed array lengths before allocating in WASM. The root package uses serde_json only in tests. No HTTP, database, blockchain or asynchronous runtime dependency is needed.

### Original reproduction

Run at repository root after the locked crates have been cached. Use the same offline Cargo flags for default checks. The local package check uses the current working tree, including untracked crate files.

```sh
cargo fmt --all -- --check
cargo check --workspace --locked --offline -j 2
cargo test --workspace --locked --offline -j 2
cargo clippy --workspace --all-targets --locked --offline -j 2 -- -D warnings
cargo test --workspace --release --locked --offline -j 2
env RUSTDOCFLAGS="-D warnings" cargo doc --workspace --no-deps --locked --offline -j 2
cargo package -p quantforge-core --locked --offline --allow-dirty -j 2
sha256sum -c fixtures/SHA256SUMS
cargo test -p quantforge-core --lib --release --locked --offline -j 2 replay_100k_fixed_fills -- --nocapture
```

All commands passed locally. Each test profile ran 37 unit and integration tests plus two Rustdoc tests. Cross-target Clippy also passed for the release WASM library. The three Draft 2020-12 schemas and 21 fixture documents or market records were checked separately with jsonschema 4.25.1. The local package contained nine files. A temporary rustc consumer linked the packaged rlib and read only its two local input files, checking FX-01, FX-02 and the 15-cent variant.

### Original measurements

Intel N150, Linux 7.4.0-2-cachyos, AC power, rustc 1.100.1, release profile. The native run started at 72 °C and ended at 75 °C. Each sample series followed one warm-up. These short tests include scheduling noise and cannot predict sustained performance.

| Workload | Median | Slowest of three | Memory observation |
| --- | ---: | ---: | --- |
| Rust ledger, 100,000 fixed fills, excluding input creation | 3.93 ms | 4.12 ms | Peak test process RSS 17,044 KiB |
| WebAssembly in Node 26.15.0, 1,000 fixed fills | 3.29 ms | 7.91 ms | Linear memory 2 MiB after test |
| WebAssembly in headless Chromium 159.0.8154.59, 1,000 fixed fills | 5.40 ms | 9.80 ms | Linear memory 2 MiB after test |

The web runs include input conversion, replay, hashing and output serialization. They exclude initialization, JSON parsing by the caller and rendering. Linear memory is distinct from browser process RSS. The final module was 383,636 bytes and its JS loader was 6,878 bytes. Their combined gzip size with `gzip -n -c` was 117,203 bytes.
