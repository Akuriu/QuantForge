# Dependency and data notices

QuantForge source and original synthetic fixtures use Apache-2.0. Dependencies retain their own licenses. The locked source versions appear in [Cargo.lock](Cargo.lock). No third-party implementation was copied into the application source. No provider dataset or externally hosted UI asset is bundled with the source.

| Component | Purpose | Declared license |
| --- | --- | --- |
| [clap](https://crates.io/crates/clap), [toml](https://crates.io/crates/toml) | Command and policy parsing | MIT or Apache-2.0 |
| [serde](https://crates.io/crates/serde), [serde_json](https://crates.io/crates/serde_json) | Typed inputs and deterministic exports | MIT or Apache-2.0 |
| [sha2](https://crates.io/crates/sha2) | Input fingerprints and deterministic seeded draws | MIT or Apache-2.0 |
| [ureq](https://crates.io/crates/ureq), [time](https://crates.io/crates/time) | Blocking HTTPS and HTTP-date parsing | MIT or Apache-2.0 |
| [rusqlite](https://crates.io/crates/rusqlite) | Transactional local storage | MIT |
| [SQLite](https://sqlite.org/copyright.html) | Bundled local database engine | Public domain |
| [wasm-bindgen](https://crates.io/crates/wasm-bindgen), [js-sys](https://crates.io/crates/js-sys) | JavaScript bindings | MIT or Apache-2.0 |
| [base64](https://crates.io/crates/base64) | Offline embedding of locally generated WASM | MIT or Apache-2.0 |

Before distributing binaries or generated web bundles, review all target-specific dependencies and preserve the applicable license texts and notices. This inventory covers direct dependencies. The Linux build also includes third-party notices such as ISC, Unicode-3.0, BSD-3-Clause, Zlib and CDLA-Permissive-2.0. See the [provider notes](docs/research.md) for independent data terms.

### Optional machine learning tools

The research environment installs [scikit-learn 1.8.0](https://github.com/scikit-learn/scikit-learn/tree/1.8.0) under the BSD 3-Clause License for logistic regression, scaling and gradient boosting. Python packages and their numerical dependencies are installed separately. No third-party historical market data is included in the repository. Review current provider terms before collecting or redistributing observations.
