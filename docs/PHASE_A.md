# Phase A: connectivity data model

Status: **implemented and tested** (154 tests; all Milestone 1 tests unchanged and passing).
Everything below is derived from the compiler (Slang) via the frontend adapter. Nothing is mocked.

## What was reused from Milestone 1 (unchanged)

project service, `HdlFrontend` ABC, frontend/normalizer DTO boundary, snapshot store + immutability
triggers, source map + edit policy, ID scheme, worker/manager, CLI skeleton.

## Minimal schema / interface changes

| Area | Change |
|---|---|
| Edge model | `ConnectivityEdge` gained `layer`, `source_lsb`, `target_lsb`, `width`, `mapping`, `binding_id`, `detail`. `EdgeKind` is now the 8 structural kinds (PORT_BINDING, CONTINUOUS_ASSIGNMENT, PROCEDURAL_ASSIGNMENT, ALIAS, CONSTANT_DRIVE, INTERFACE_BINDING, MODPORT_BINDING, BIDIRECTIONAL). DRIVES/LOADS were removed from the enum: they are *resolved* relations, which are the `RESOLVED` layer of the same table (populated in Phase C). |
| New entities/tables | `Endpoint`, `DataType`, `InstanceParameter`, `EndpointConnectivitySummary` (`endpoint_connectivity_summary`), `CheckFinding` (`check_findings`; populated by Phase D). |
| Spec names over M1 tables | views `compilation_snapshot` (= `snapshots`), `formal_declaration` (= `ports` UNION `parameters`), `port_binding` (= `port_connections`). No M1 table was renamed. |
| Frontend export | `RawInstance` now carries `endpoints`, `assignments`, per-connection `expr` (a language-neutral `RawExpr` tree), interface-binding info. |
| Builder | new `model/connectivity/builder.py`: raw export -> endpoints, range edges, summaries. Replaces the M1 "NOT IMPLEMENTED" stub. |
| Schema version | v2, with `v1 -> v2` migration (refuses if old edges are non-empty; they never were). Tool version 0.2.0 so snapshots made before connectivity can never be mistaken for current ones. |
| `PortConnection` | gained `port_endpoint_id`. |

## Model

* **Endpoint** id = `ep:<hierarchical path>`; one per elaborated port/net/variable/interface instance/
  interface member; constants get `ep:const:<binding>`. A port and the net inside carrying it are one
  PORT endpoint (non-ANSI differently-named internals are linked by an ALIAS edge).
* **Edge** = `source[source_lsb +: width] -> target[target_lsb +: width]` with a `MappingKind`;
  a bus is one row. Offsets are LSB-relative (declared `[msb:lsb]` is translated).
* **UNKNOWN** mapping: dependency is recorded, bit mapping is *not guessed*; `lsb/width` are NULL and
  `detail` says why. Such an endpoint has `fully_driven = NULL` ("undecidable"), never "undriven".
* Mapping kinds produced today: DIRECT, TRUNCATED, ZERO_EXTENDED, SIGN_EXTENDED (from the compiler's
  own implicit conversions + real signedness), CAST (explicit casts), UNKNOWN.

## Unsupported / deferred (explicit, not silent)

| Case | Behaviour now | Phase |
|---|---|---|
| concatenation, replication, unary/binary/ternary operators | one UNKNOWN edge per referenced endpoint; expression tree is exported but not yet persisted/mapped | B |
| `expression_operand` table | not created yet (it would be empty until B) | B |
| REVERSED, REPLICATED, CONCATENATED mappings | enum values exist, never produced yet | B |
| dynamic indices, selects on ascending ranges `[0:7]`, unpacked arrays, packed multi-dim, struct/union members | UNKNOWN with reason | B |
| block-local variables (`tmp` inside `always_comb`) | not endpoints; reported as NOTE diagnostics `conn-source-unresolved` / `conn-target-unresolved`; dependencies *through* them are not traced | B |
| control dependencies (`if`/`case` conditions) | not data edges | D (checks) |
| interface member accesses inside modules (`b.valid`) | not resolved; the interface *binding* is | F |
| variable declaration initializers (`logic x = 1'b0`) | initial values, no edge (net initializers `wire w = e;` ARE edges) | - |
| resolved driver->load layer, hierarchy collapsing, tracing | `layer = RESOLVED` exists in the schema, unpopulated | C |
| check engine | `check_findings` table exists, unpopulated | D |
| VHDL / black boxes | unchanged from M1 (explicit NOT IMPLEMENTED) | - |
| Endpoints per instance are materialised (no grouping of replicated instances yet) | fine at current scale; grouping is a query-layer concern | C/E |
