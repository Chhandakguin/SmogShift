# SmogShift Requirements Traceability

**Source Authority:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md` (Sections 1–74, D01–D111, D106 amendment).

## Requirement Families
- **Product Scope & Six Industries:** `docs/PRD.md` (IND001 Construction, IND002 Agriculture, IND003 Delivery, IND004 Municipal services, IND005 Security, IND006 Industrial operations).
- **Architecture & Process Boundaries:** `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/FLOWS.md` (FastAPI backend, optimization worker, monitoring process, independent frontend, SQLite Round 1).
- **Data Schema:** `docs/DATABASE.md` (30 core logical entities, immutable snapshots, `H31` activity states, `D106` capped baseline earnings, per-stage solver results).
- **Optimization & Constraints:** `docs/OPTIMIZATION.md`, `docs/CONSTRAINTS.md` (`H01–H36` with `H27` superseded and `H36` proposed, `F01–F03`, `S01–S05`, `V01`, `BPR`/`WPR`, `no-recommendation` policy).
- **Benchmarks & Validation:** `docs/BENCHMARKS.md` (B1 Greedy, B2 Deterministic CP-SAT, B3 Robust CP-SAT, `AB01–AB07`, 7-day sequential simulation).
- **Security, Testing & Governance:** `docs/SECURITY.md`, `docs/TESTING.md`, `docs/CODE_STYLE.md`, `docs/DECISIONS.md`.
- **Design System (Preliminary):** `docs/DESIGN_SYSTEM.md` (pending Google Stitch exploration and human approval).

## B02-C acceptance trace

| Requirement | Implementation | Targeted evidence |
| --- | --- | --- |
| Versioned scheduling inputs, immutable drafts and validated snapshots | `core/inputs.py`, `services/snapshots.py` | All six fixtures in two sizes, invalid references, coefficients, canonical hash and read-time checks |
| H23/H34 and D106 persistence | `database/models.py`, Alembic `0002`, `database/repository.py` | Unknown terms, raw database checks, individual cap/loss, cohort ratios and legacy migration preflight |
| Six industry configurations and illustrative S01–S05 trajectories | `fixtures/synthetic.py` | Reproducibility, approved sizes, zone/time coverage and distinct trajectories |
| Import mapping with explicit confirmation | `services/imports.py` | Exact/fuzzy suggestions, collisions, changed review token and unconfirmed import rejection |
| Organization-scoped access | `database/repository.py` | Same-organization retrieval, foreign snapshot/plan rejection and relational isolation matrix |

Implementation paths above are relative to `backend/src/smogshift` except Alembic revisions under `backend/migrations`. Acceptance tests are under `backend/tests`. B06 owns authenticated API authorization, B08 owns Gemini integration, and B09 owns benchmark execution.


## B03 acceptance trace

| Requirement | Implementation | Targeted evidence |
| --- | --- | --- |
| Open-Meteo `cams_global` ingestion, local-window normalization & freshness | `services/forecasts.py` | `test_forecasts_scenarios.py` (30s deadline, UTC->local slots, no zero-fill, 2h TTL, future/NaN rejection) |
| Uncertainty scenarios & `V01` dominance/duplicate detection | `services/scenarios.py` | `test_forecasts_scenarios.py` (5 clamped scenarios, equal coverage, negative conc rejection) |
| CAQM HTTPS retrieval, PyMuPDF/HTML parsing, reviewed rules & fail-closed eligibility | `services/regulatory.py`, `services/regulatory_review.py`, `services/eligibility.py` | `test_regulatory_eligibility.py` (allowlist, streaming limit, PyMuPDF, 1h TTL, fail-closed checks) |
| 9-entity persistence, migration `0003` & DB-derived operational readiness | `services/b03_persistence.py`, `services/operational.py`, `services/snapshots.py`, Alembic `0003` | `test_b03_integration.py`, `test_b03_consumption.py` (190 tests independently passed, 66 manifest hashes verified) |

**Preserved Operational Release Gates:** Authenticated review (`B06`), regulatory supersession reconciliation, authoritative input consistency, and source freshness.


## B04 acceptance trace

| Requirement | Implementation | Targeted evidence |
| --- | --- | --- |
| Sparse CP-SAT model, `H01–H36` (`H27` superseded, `H36` proposed), `D106` & `F01–F03` | `solver/contracts.py`, `solver/cpsat_model.py`, `solver/scheduling.py`, `solver/accounting.py`, `solver/preflight.py` | `test_solver_core.py`, `test_solver_hierarchy.py` (88 mathematical tests passed) |
| Independent validator, `B1` greedy comparator & `V01`/Pareto filtering | `solver/validator.py`, `solver/greedy.py`, `solver/pareto.py` | `test_independent_validator.py`, `test_solver_greedy_pareto.py` (included in 88 tests) |
| Solver persistence, migration `0004` & delivery boundary | `solver/persistence.py`, Alembic `0004` | `test_b04_integration.py`, persistence suite (26 persistence cases passed, `0004` parity verified) |

**Preserved Operational Release Gates:** Authenticated review (`B06`), regulatory supersession reconciliation, authoritative input consistency, and source freshness (`B05–B09`).


## B05 conditional acceptance trace (Simulation & Clean-Install Development)

| Requirement | Implementation | Status / Targeted evidence |
| --- | --- | --- |
| `IMP-019–021` execution-prefix math & non-hourly policies | `solver/contracts.py`, `solver/execution.py`, `solver/accounting.py`, `solver/cpsat_model.py`, `solver/validator.py` | **PASS** (`124` mathematical tests; preserved unchanged) |
| Migrations `0005` & `0006` (composite org FKs, `ExecutionReview`, `InterventionAuthorization`, `MonitoringSource`, fenced leases, nullable `model_run_at`) | `migrations/versions/0005_b05_execution_monitoring.py`, `0006_b05_reviewed_evidence.py`, `database/models.py` | **PASS** (`compare_metadata() == []` on fresh & populated upgrades; `0001–0004` unchanged) |
| `IMP-022` & `R01–R06` (legacy isolation, reviewed eligibility/zones, regional quantization, lease contention, source-bound invalidation, nonnegative entitlements) | `services/execution_evidence.py`, `services/intervention_evidence.py`, `services/monitor_runtime.py`, `services/monitoring.py`, `services/interventions.py`, `services/backlog.py`, `services/wageshield.py`, `monitor/main.py` | **PASS** (`23` `test_b05_imp022.py` + `70` existing B05 tests = `93 passed`; `179` affected B02/B04 regression tests passed) |

**Residual Limitation:** Legacy pre-`0006` unbound `monitoring_jobs` (`source_event_id IS NULL`) are isolated (`legacy_unbound_isolated`) and valid source-bound follow-ups are promoted; legacy rows without a `MonitoringSource` cannot invent event-source bindings. **Operational Release Gates Preserved:** `B06` authenticated RBAC, human operational approval, regulatory supersession reconciliation, authoritative input consistency, and source freshness.
