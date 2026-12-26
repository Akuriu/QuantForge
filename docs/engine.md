# QuantForge replay contracts

These are synthetic, simulation-only inputs. Every file under `fixtures/`, including the schemas, is original synthetic project material covered by Apache-2.0. The value `synthetic: true` means **FICTIF**. No currency or position exists outside a replay.

The root library re-exports `quantforge_core` for existing `quantforge::` callers. The fixed-fill API keeps its original `Scenario`, `Fill`, `Event`, `Report` and `ReplayError` types. An earlier identifier repeated after a gap now reports `DuplicateEvent`. An unseen identifier below the last one reports `InvalidSequence`.

## Input boundaries

Use the schemas in [fixtures/schemas](../fixtures/schemas) for structure. Enforce the remaining checks in the reader. Each document is UTF-8, at most 1,048,576 bytes, with up to 10,000 events and 4,096 bytes per JSONL record excluding LF or CRLF. Market streams count the start line as one event. The final newline is optional. Reject blank records, unknown and duplicate fields, backwards reception times and repeated or decreasing sequences. Equal timestamps use ascending sequence. Gaps in identifiers are valid.

Callers should cap reads at `wire::MAX_BYTES + 1` before passing the bytes to the engine. The parser accepts complete documents in memory. It never sorts, repairs or executes a prefix of invalid input. The public in-memory `replay` function also supports larger trusted scenarios.

Sequence and time fields are integer tokens from 0 to 9007199254740991, with reception in UTC milliseconds. Use decimal strings for money, prices and quantities. A nonnegative amount is either `"0"` or a nonzero digit followed by digits and must fit `u128`. Signed realized values use `i128`. Reject negative zero, signs on unsigned input, leading zeroes, fractions, exponents and overflowing intermediates. Scales count decimal places. Changing units requires a supported profile.

## Fixed fills

`Scenario::from_json` loads [FX-01](../fixtures/fx01.json). `Scenario::from_jsonl` loads [FX-02](../fixtures/fx02.jsonl). Both accept either case in their respective framing. The JSONL header contains all fields except `events`, followed by one event object per line. The JSON schema identifier is `qf-scenario/1`. The cost model is `fixed-fill/1`. Incompatible versions return the received and supported identifiers. There is no previously released format to migrate.

`Config::FIXED_FILL` declares whole units of DEMO_A, USD cents and 0.001 USD price ticks. Gross ticks equal units times price ticks. Round a purchase up and a sale down to cents. Record the adverse difference in ticks. Reject a zero gross amount, zero quantity or an unaffordable fee. `replay(&scenario)` applies cash and position checks. The fixed-fill profile tests accounting in isolation.

For an auditable export use `wire::run(bytes, format)`, then `wire::export(&proof, format)`. The returned proof also exposes the ledger through `proof.report()`. JSON returns one `qf-report/1` object. JSONL returns its summary without `journal` followed by one journal row per input event. A closed market is a journal event with null gross and rounding and no fill or fee. Cash and liquidation coincide in this profile because open units have no executable exit quote.

| Synthetic case | Hand calculation in cents | Remaining units |
| --- | --- | --- |
| FX-01 | 10000 − 100 − 1 + 120 − 1 = 10018 | 0 |
| FX-01 at 15 cents per fill | 10000 − 100 − 15 + 120 − 15 = 9990 | 0 |
| FX-02 | 10000 − 100 − 1 = 9899 | 100 |

A fixed-fill input hash uses SHA-256 over compact UTF-8 JSON with no trailing newline. Reconstruct the document in this key order, including for JSONL.

- Header keys are `schema, synthetic, profile, currency, scale, initial_minor, asset, quantity_scale, price_scale, events`.
- Events stay in input order with keys `type, seq, received_ms`, then `units, price_ticks, fee_minor` for fills only.
- Serialize integers in ordinary decimal notation. No source whitespace, engine version, elapsed time or output data enters the digest.

Use `verify::compare(reference_json, candidate_json)` on UTF-8 byte slices up to 8 MiB each. Compare to the trusted [FX-01](../fixtures/fx01.report.json) or [FX-02](../fixtures/fx02.report.json) reference. The comparator parses reports independently of replay, checks units and the cost model, compares journal rows before totals, and ignores differing engine package versions. The signed cash difference is candidate minus reference. A missing sale fee produces `Cash { seq: 2, delta: "+1" }`. Protect the reference separately. A matched digest alone cannot establish provenance.

## Chronological replay

`market::replay_jsonl(bytes)` accepts [market records](../fixtures/schemas/market.schema.json) and returns a `qf-market-report/1` JSON string or a structured `wire::Error`. Every line carries `qf-market/1`, one common dataset identifier, a synthetic flag, a sequence, reception time and an event. Names are 1–64 ASCII letters, digits, dots, underscores or hyphens. The first event declares USD scale and starting cash, the age and latency limits in milliseconds, fees, slippage and model. All settings are required. The report retains the resolved settings and model version.

| Event | Economic effect |
| --- | --- |
| `observation` | Establish immutable asset identity and scales. A later fresh observation may settle one earlier eligible intention. Optional `source_ms` is never used to backdate a decision. |
| `buy` | Reserve a maximum debit including fees. Available funds equal total cash minus reserved cash. |
| `sell` | Reserve atoms against the position. Only one order per asset can be pending. |
| `gap`, `market_unavailable` | Block new orders until a fresh executable observation arrives. Preserve quantities, basis and pending exits. |
| `cancel` | Release the named pending order. An unknown order produces a refusal. |

The virtual clock advances on reception. Expiry is checked before each event, in asset identifier order. A buy expires after 90,000 ms. An expired sell retains its original identifier for a retry at the next eligible observation. An explicit simulated failure releases the order and charges only the fixed cost when affordable. Three failed exits within 300,000 ms block another exit request until the oldest failure ages out. A local refusal costs zero. Nothing settles at end of input.

The model `adverse-depth/1` treats `depth_atoms` as one observation's executable quantity. Missing depth, zero depth and stale source data have distinct diagnostics. Quotes older than `max_age_ms` cannot authorize a new order. Missing source time stays null. The `full` model refuses insufficient depth. The explicit `partial_depth` model clips to available atoms and releases the unfilled remainder. There is no inference of depth from total liquidity. The optional observation flag `fail` is an explicit synthetic failure, with no random draw.

For a price in minor units per atom, multiply ticks by 10000 plus buy slippage or minus sell slippage, then divide by 10000 times 10 raised to `price_scale + quantity_scale - scale`. This exponent must be in 0 through 34 and each individual scale in 0 through 18. Calculate with integer ratios. Deduct fixed fees from buy budgets before dividing by one plus the proportional fee rate. Round nominal and purchased atoms down, buy gross up, sale gross down and proportional fees up. The journal includes unused cash, unfilled atoms, adverse gross rounding as a fraction of a minor unit, and fee rounding over 10000. Allocate average cost including buy fees proportionally on sale, rounding allocated cost down. The final sale consumes the remaining basis. Realized sale results exclude separately booked failure costs.

The report includes cash, reservations, fees, ordered journal rows and positions keyed by opaque asset identifier. A row links to the triggering sequence and, when applicable, the original order sequence. Expiry rows can share their trigger with a subsequent observation row. At most 64 assets are accepted. The profile does not compute a portfolio liquidation estimate, use real quotes or run a strategy.

[FX-03](../fixtures/fx03.jsonl) checks that a price gap cannot change earlier decisions. [FX-04](../fixtures/fx04.jsonl) checks entry suspension. [FX-05](../fixtures/fx05.jsonl) checks independent positions sharing one symbol. Their input values are synthetic test choices. The reference checks are behavioral. The market profile has no independent numerical goldens.

## Incremental sessions

`market::Session::start` consumes the start record. Pass each subsequent record without its LF terminator to `session.push(bytes)` and use the returned session. A failure consumes the invalid replay. Read `cash_minor`, `reserved_minor`, `units`, `pending` and `state` between observations. Call `finish` to serialize that prefix. No future observation is required. The [experiment driver](experiments.md) uses this same path for strategy decisions and records the applicable sequence.
