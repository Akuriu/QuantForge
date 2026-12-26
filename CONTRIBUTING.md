# Contributing to QuantForge

Start with `cargo run -- demo` and the [research protocol](docs/experiments.md). Keep the core deterministic. The application orchestrates data collection, local storage and reports. All trades stay virtual.

## Local verification

Use stable Rust 2024, rustfmt, Clippy, a C compiler and a linker. Fetch the locked dependencies once if necessary. After that, checks can run without network access.

```sh
cargo fetch --locked
cargo fmt --all -- --check
cargo check --workspace --locked --offline -j 2
cargo test --workspace --locked --offline -j 2
cargo clippy --workspace --all-targets --locked --offline -j 2 -- -D warnings
cargo test --workspace --release --locked --offline -j 2
cargo doc --workspace --no-deps --locked --offline -j 2
sha256sum -c fixtures/SHA256SUMS
cargo run --manifest-path examples/consumer/Cargo.toml --locked -j 2
```

See [WASM verification](docs/wasm.md) for cross-target parity and browser checks. Run `cargo build -p quantforge --release --locked --offline -j 2` and `python3 scripts/measure.py` on Linux for process timings. Use a quiet machine. Record the CPU, power source, compiler, workload, repetitions, peak RSS and timing scope.

## Add a strategy

Register a versioned identifier in `src/lab.rs`. Add its causal predicate to `decision` with an explanation and explicit missing-data behavior. The driver enforces common portfolio constraints and costs. Preserve the cash, passive and seeded controls. Add a hand-checkable test, change later data and verify the earlier decision prefix. Keep the output schema and experiment ID aligned with rule changes.

## Review checklist

Describe the hypothesis before looking at outcomes. Report losses, exclusions and changes to data coverage. Supply small original synthetic fixtures and unit conventions. Verify negative cases and document any changed public contract. Identify AI assistance and code provenance. Keep provider dumps, generated reports and local databases out of pull requests. Follow [SECURITY.md](SECURITY.md) for sensitive reports.

## Browser terminal and static demo

```sh
python3 scripts/public_demo.py
node --test tests/*.test.mjs
python3 -m pip install playwright
python3 -m playwright install chromium
python3 tests/terminal.py
python3 tests/public_demo.py
git diff --exit-code -- docs/demo
```

Run browser checks in an isolated environment. The two suites use controlled responses or fictional data and do not require market access. Regenerate the distributable HTML after editing terminal assets. Keep the synthetic adapter separate from the live path.

## Research regression checks

Run the [synthetic workflow](README.md#run-the-synthetic-learning-experiment) in a fresh directory. Compare the generated HTML to `docs/demo/lab.html`. Run `python -m unittest discover -s tests -p 'test_*.py'` and `cargo test --locked --example paper_model -j 2`. Keep historical snapshots, trained parameters and private recorder archives out of Git. Do not mix observational labels with fictional fills.
