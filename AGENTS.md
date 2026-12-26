# QuantForge — Engineering guidelines

QuantForge is an Apache-2.0 quantitative research and market simulation
project. Use stable Rust, edition 2024. All funds and executions are virtual.

## Scope and ownership

- Work only in this repository. Inspect the current files and Git status
  before editing. Preserve existing work. Ask before moving files, making
  destructive changes or starting another delivery lot.
- Work autonomously within the approved scope. Explain shared changes before
  editing. Do not require exercises or pause for teaching unless the
  maintainer resumes mentoring.
- **HUMAN** owns `src/main.rs`, CLI commands, menus, messages, user settings,
  basic statistics, first functional tests, simple public data integrations,
  web UI, charts, README, user guides, examples, screenshots, deployment
  and routine maintenance. Leave these to the maintainer unless explicitly
  requested.
- **CODEX** owns approved engine work, exact arithmetic, ledger invariants,
  deterministic simulation, advanced algorithms, engine unit and property
  tests, regressions, Rust API documentation, measurements and WASM bindings.
- **SHARED** covers Cargo manifests and lockfiles, this file, public APIs,
  data contracts, integration tests, SQLite, CI, versions and releases.
  Coordinate changes with the maintainer.
- Use English for code and public documentation and French for collaboration.
  Identify AI-assisted work honestly. Never change activity tracking, simulate
  activity, fabricate commits or rewrite history.
- Do not change the license or system configuration, create parallel projects
  or leave services running. Never commit, push, publish, deploy or submit
  externally without explicit authorization.

## Engineering

- Keep the smallest useful structure. Justify each dependency. Keep the
  simulation core independent of the CLI, UI, network, databases, wall clock,
  external services and blockchain libraries.
- Use exact integers with declared units and checked arithmetic. Document
  units, rounding and errors. Avoid unchecked `unwrap` and `expect` in
  production. Obtain approval and justify any use of unsafe code.
- Apply each execution and its fees atomically, once. Reject overdrafts and
  overselling. Reconcile balances with movements. Preserve positions when an
  exit is unavailable. Separate realized results from estimated liquidation.
- Preserve deterministic event order. Never use future observations for
  earlier decisions. Distinguish missing data from zero. Label synthetic data.
- Validate untrusted inputs. Never include secrets, personal data or private
  project notes. Never add wallets, signing, deposits, real orders, transaction
  submission or promises of returns. Keep any future market access read-only,
  restrict destinations and methods, and bind local services to loopback.
  Public demos must work independently of private data.

## Documentation lookup

Use Context7 MCP for library, framework, SDK, API, CLI and cloud service
questions, including configuration, migrations and library-specific debugging.
Skip unrelated refactors, reviews and general programming concepts.

1. Start with `resolve-library-id` unless an exact library ID was supplied.
2. Select the most relevant authoritative match by name, version, coverage,
   reputation and score. Refine the query if needed.
3. Use `query-docs` for each distinct concept. Combine only interacting
   concepts. Keep requests free of confidential information.
4. Base the answer on the retrieved documentation.

## Verification

Limit compilation to two parallel jobs. Keep default tests reproducible
offline. Add an engine test for each non-trivial behavior and regression.
Run the relevant checks from the repository root.

```sh
cargo fmt --all -- --check
cargo check --workspace -j 2
cargo test --workspace -j 2
cargo clippy --workspace --all-targets -j 2 -- -D warnings
```

Use locked, offline builds where applicable. Report changed files, actual
command outcomes, public interfaces, reproduction steps, limitations and
remaining work. Separate measured results from estimates. Never invent
tests, performance numbers, financial results or external validation.
