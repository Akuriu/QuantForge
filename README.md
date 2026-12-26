# QuantForge

Open-source algorithmic trading research and simulation infrastructure built in Rust.

QuantForge studies Solana memecoin markets. It asks whether a signal observed at one point in time precedes an exceptional price move, and how much of that move a virtual portfolio could capture after costs and limited liquidity.

**SIMULATION ONLY.** The offline experiment uses synthetic data. The optional scanner reads public market data. The two datasets stay separate. There is no wallet, signing interface, order submission or real execution.

## Quickstart

Use recent stable Rust with Cargo, a C compiler and a linker. SQLite is compiled from source. The build defaults to two jobs. A first build needs the locked Cargo packages. After caching them, Cargo accepts `--offline` before the command separator.

```sh
cargo run -- demo
cargo run -- doctor
cargo run -- dashboard
```

Open the HTML path printed by the last command in a modern browser. The report works locally with no server. Choose a strategy, compare liquidation against the last mark and step through the execution journal. The chart follows observation order. Several observations can share a timestamp.

The demo sends 100 observations from four synthetic markets through five independent portfolios with the same initial USD 1,000 and costs. It includes a climb, a collapse, a closure and a volume spike. With the [default policy](config/demo.toml), BuyAndHold ends with USD 400 in cash, USD 956.83 in estimated liquidation and one blocked position. Momentum ends at USD 1,178.33. Removing its largest positive contribution leaves a loss of USD 39.38. These examples demonstrate accounting and sensitivity. They provide no evidence of real returns.

## Reproduce an experiment

```sh
cargo run --offline -- tape --output reports/input.json
cargo run --offline -- backtest reports/input.json --config config/demo.toml --json --output reports/comparison.json
cargo run --offline -- research reports/input.json --output reports/study.json
cargo run --offline -- replay fixtures/fx03.jsonl --format market
cargo run --offline -- verify-case --case FX-01 --actual fixtures/fx01.report.json
cargo run --offline -- --help
```

Run `dashboard` first to create `reports/`, or supply an existing directory. Output files use exclusive creation. Use a fresh name on repeat runs. The global `--json` flag selects structured reports where a summary is available. The [experiment protocol](docs/experiments.md) describes signals, exit variants, costs, input limits, error codes, cohort exclusions and uncertainty.

## Save paper portfolios

```sh
cargo run -- paper start --name trial --to 20
cargo run -- paper pause --name trial
cargo run -- paper status --name trial
cargo run -- paper resume --name trial
cargo run -- paper advance --name trial --to 60
cargo run -- dashboard --paper trial
cargo run -- paper advance --name trial
```

Each call processes a bounded prefix. `--to` is an absolute event count. Omit it on advance to finish the tape. Use `paper stop` to retain an unfinished snapshot permanently. The browser only plays a saved report. The CLI controls the SQLite checkpoint. There is no background process.

## Optional read-only scanner

```sh
cargo run -- scan --json
cargo run -- scan --offline
cargo run -- coverage
cargo run -- dashboard --with-scan
```

Only `scan` without `--offline` requests provider data. Review the [provider selection and terms](docs/research.md) first. Use `scan --mint ADDRESS` or `scan --watchlist PATH` for up to ten public base mints, one per line. Use `inspect ADDRESS` to view saved history. Never use private key material as input. A latest-profile sample is selective and can include non-memecoins. Pool creation, mint creation and discovery have different meanings. An absent observation cannot establish disappearance.

The scanner page requires a successful saved batch and explicit `--with-scan`. It is a static snapshot. Keep reports containing provider data private. Missing executable depth prevents attaching real quotes to the synthetic execution engine. No model is trained or calibrated.

## Develop

- [Independent consumer](examples/consumer/src/main.rs) and [engine contracts](docs/engine.md)
- [WebAssembly build and TypeScript interface](docs/wasm.md) including optional dashboard replay
- [Engineering status and measurements](docs/engineering-status.md)
- [Contributing](CONTRIBUTING.md), [security](SECURITY.md), [roadmap](ROADMAP.md) and [changes](CHANGELOG.md)

Apache-2.0. See [LICENSE](LICENSE). Third-party data is subject to separate conditions.
