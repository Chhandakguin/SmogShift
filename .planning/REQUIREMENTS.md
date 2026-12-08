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
