# Security policy

QuantForge is research software. It never needs a seed, wallet connection, private key or trading permission. Use a trusted checkout, a current browser and a private working directory. Treat downloaded reports, modules and SQLite files as untrusted. Never open a database together with an untrusted WAL. Only embed WASM artifacts you built locally.

The scanner accepts public Solana mint addresses, restricts requests to two HTTPS paths, disables redirects, bounds response sizes and retains normalized fields. It sends requested public mints to DEX Screener. The Rust-generated offline dashboard starts no service, makes no external requests and includes public observations only on explicit request. The separate connected terminal queries public HTTPS endpoints and a public launch WebSocket under a restricted Content Security Policy. It sends requested public pool/mint addresses to providers, which may log network metadata. API responses are untrusted; no credentials are needed. The synthetic demo blocks network and image requests, and uses isolated browser storage. Generated HTML contains executable local application code. Keep snapshots containing local or third-party data private.

The checksums detect accidental changes. They cannot authenticate untrusted input. Database retention is manual. A full disk can prevent writes. The SQLite page limit excludes temporary files and WAL space. Verify free space before collection. There is no independent security audit or supported release series yet.

For sensitive findings use the repository's private vulnerability reporting channel if enabled. If unavailable, request a private contact in a minimal issue without disclosing details. Include a version and synthetic reproducer privately. Avoid credentials, wallet information, production data and identifying logs.

The optional cloud recorder is a distinct, private deployment. Do not expose its stored observations, administrative routes or secrets through the public demo.

Research inputs may identify a private watchlist. Store them under the ignored `.quantforge/`, `datasets/` or `reports/` directories. Only use the private sync command with your own verified workers.dev hostname and an interactive terminal. Do not share a password in an issue, a URL or a notebook. Input hashes identify exact snapshots without authenticating their provenance. The portable linear model is JSON data. Do not load downloaded Python pickle files. The public research report is generated from fictional observations only.
