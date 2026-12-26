# WebAssembly integration

The bridge runs the same native replay functions in a browser. It takes UTF-8 bytes from the caller and returns a JSON string. Calls are synchronous. There are no market connections, persistent state or background tasks.

## Build and parity

Use stable Rust 2024 with the `wasm32-unknown-unknown` standard library, wasm-bindgen CLI 0.2.130 matching Cargo.lock, and Node 26 for the test. The commands assume cached Cargo dependencies and an available target and CLI.

```sh
cargo build -p quantforge-wasm --target wasm32-unknown-unknown --release --locked --offline -j 2
wasm-bindgen --target web --out-dir target/wasm target/wasm32-unknown-unknown/release/quantforge_wasm.wasm
cargo test --release --locked --offline -j 2 -p quantforge-wasm --test parity -- --nocapture > target/wasm/native.txt
node tests/wasm.mjs < target/wasm/native.txt
```

If the matching standard library and CLI are staged under `target/wasm-tools` for local verification, replace the first two commands with the following. These temporary artifacts are outside version control.

```sh
env CARGO_TARGET_WASM32_UNKNOWN_UNKNOWN_RUSTFLAGS="--sysroot=$PWD/target/wasm-tools" cargo build -p quantforge-wasm --target wasm32-unknown-unknown --release --locked --offline -j 2
target/wasm-tools/wasm-bindgen --target web --out-dir target/wasm target/wasm32-unknown-unknown/release/quantforge_wasm.wasm
```

The test compares serialized reports byte for byte. It covers both fixed scenarios at each fee from 0 through 15 cents and three market streams. It also checks JSONL, malformed and oversized inputs and a duplicate sequence. For browser automation, `node tests/wasm.mjs --browser < target/wasm/native.txt` emits the same test as an expression with the compiled artifacts embedded. Run that generated expression in an isolated blank test page.

## TypeScript contract

Keep the generated `quantforge_wasm.js`, `quantforge_wasm.d.ts` and `quantforge_wasm_bg.wasm` together. Import the default initializer and named exports from the JavaScript module. Await the initializer once before invoking either function. It resolves the module relative to the JavaScript file. A rejected initializer is a load failure. The following signatures describe the bridge and its decoded result types.

```ts
declare function replay(input: Uint8Array, json_lines: boolean): string
declare function replayMarket(input: Uint8Array): string

type Decimal = string
type Failure = {
  schema: "qf-error/1"
  error: {
    code: "InputTooLarge" | "TooManyEvents" | "LineTooLong" | "InvalidRecord"
        | "UnsupportedVersion" | "ClockRegression" | "Replay" | "Encoding"
    seq?: number
    line?: number
    column?: number
    limit?: number
    reason?: string
    supported?: string
    received?: string
  }
}
type FixedReport = {
  schema: "qf-report/1"
  synthetic: true
  engine_version: string
  cost_model: "fixed-fill/1"
  input_sha256: string
  cash_minor: Decimal
  fees_minor: Decimal
  liquidation_minor: Decimal
  open_units: Decimal
  exit_blocked: boolean
  journal: Array<{
    seq: number
    received_ms: number
    state: "filled" | "market_unavailable" | "exit_blocked"
    gross_minor: Decimal | null
    rounding_ticks: Decimal | null
    fee_minor?: Decimal
    cash_after_minor: Decimal
    units_after: Decimal
  }>
}
type MarketReport = {
  schema: "qf-market-report/1"
  synthetic: true
  engine_version: string
  cost_model: "adverse-depth/1"
  cash_minor: Decimal
  reserved_minor: Decimal
  fees_minor: Decimal
  positions: Record<string, {
    symbol: string
    units_atoms: Decimal
    quantity_scale: number
    basis_minor: Decimal
    realized_minor: Decimal
    blocked: boolean
  }>
  journal: Array<{
    seq: number
    received_ms: number
    asset: string
    order_seq: number | null
    state: string
    reason: string | null
    price_ticks: Decimal | null
    cash_minor: Decimal
    reserved_minor: Decimal
  }>
}
type ResultDocument = FixedReport | MarketReport | Failure
```

The types show the integration subset. See the [complete fixed report schema](../fixtures/schemas/report.schema.json) and [engine contract](engine.md). Decode with `JSON.parse` and narrow on `schema`. Handle unknown versions as failures. Keep decimal strings intact or convert with `BigInt` for exact arithmetic. Only sequences and time fields use safe integer identifiers. A null value means unavailable. Show a blocked exit as held units. For fee changes, clone the input, update each fill's `fee_minor` string, then encode the document with `TextEncoder`. Export the returned JSON unchanged.

Bound files to 1 MiB before reading. The WASM entry points also check the byte array length before copying. Use a worker for larger replays if needed. The smoke test measures invocation through serialization, excluding startup, layout, rendering and result parsing.

## Local dashboard

After building the bindings above, run `cargo run -- dashboard --wasm` from the trusted project root. Only use locally built artifacts. The command embeds the JavaScript loader and WASM bytes in the HTML. In Research lab, run FX-01 or FX-02 with a fee in whole cents, select a chronological fixture, or open a local JSON or JSONL scenario and select the matching format. File size is capped before reading. The report is shown as text. Native Rust produces the five-strategy comparison before the browser opens. The browser does not submit imported files to any server.

To exercise the UI, open the generated HTML in a current Chromium browser and evaluate [the browser checks](../tests/dashboard.js) in that page. The assertions use the default demo. The scanner checks apply when a local snapshot is explicitly included. The default HTML works without a WASM toolchain. The frontend is plain JavaScript with no TypeScript build or asset downloads.
