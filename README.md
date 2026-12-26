# QuantForge

**Open-source Solana market observation and reproducible simulation, built in Rust.**

QuantForge is an experimental toolkit for studying newly launched and established token markets, observing public market activity and evaluating historical hypotheses under explicit fees, latency and liquidity constraints. It combines a browser terminal with a deterministic Rust research engine.

[Terminal guide](docs/terminal.md) · [Research protocol](docs/experiments.md) · [Release candidate](docs/release-v7.md) · [Audit](docs/audit-v7.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

**V7 release candidate · Apache-2.0 · Read-only market access · Virtual execution only**

## Try QuantForge

Clone the V7 branch, then open the demo landing page in a browser. No Rust build, wallet, API key or package manager is needed for either web demonstration.

```sh
git clone --branch cloud/v7 https://github.com/Akuriu/QuantForge.git
cd QuantForge
python3 scripts/public_demo.py
# Open docs/index.html in your browser.
```

| Mode | What you can explore | Data |
| --- | --- | --- |
| Connected terminal | Candles, EMA/RSI, recent swaps, pool search, new pools, launch discovery, watchlist | Public provider feeds; network required |
| Synthetic terminal | The same interface with seven fictional markets | Generated locally; no API requests |
| Rust research engine | Exact ledger, event replay, costs, exits and paper portfolios | Synthetic experiments and explicitly imported scenarios |
| Optional recorder | Bounded public observations for future research | Requires separate private Cloudflare deployment |

The connected terminal requests public quotes and chart history. It does not provide complete coverage of every Solana asset or guaranteed real-time data. The synthetic demonstration never contacts market providers. The app cannot submit transactions or sign orders.

## Architecture

```text
Public data providers -> Connected terminal -> local browser watchlist
                     -> optional private recorder -> isolated observations
Synthetic fixtures -> quantforge-core -> CLI / WASM -> research reports
```

The observation and execution paths remain separate. No trained predictive model, real execution engine or verified profitability is claimed.

See the [complete terminal guide](docs/terminal.md) for all V6 controls, provider sources, refresh intervals and limitations.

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
