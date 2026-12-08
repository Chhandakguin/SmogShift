# SmogShift Project State

- **Current milestone:** `B03` Complete (accepted for simulation-based solver development: 190 tests independently passed, 66 manifest hashes verified, V5.0 unchanged, migrations 0001/0002 unchanged; 0003 added). Next: `B04` Planning.
- **Authorized baseline:** `main` at `fe4df78e61e4ce01722a7ed903db699c2080ad1f`.
- **Preserved Operational Release Gates:** Authenticated review (`B06`), regulatory supersession reconciliation, authoritative input consistency, and source freshness.
- **Authority:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md`, SHA-256 `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`. Sections 41, 44, 61–64 and D106 govern persistence and fixtures.
- **Decision provenance:** User approved B02-C completion and a new 0002 revision with financial preflight on 2026-12-08. The migration preserves 0001 and blocks populated pay-term, projection or disruption-ledger tables for explicit reconciliation.
- **Local verification:** 170 targeted tests passed across seven modules. Fresh and legacy migration cases, ORM metadata parity, SQLite foreign keys, snapshot integrity and the D106 two-worker case passed. One intermediate test fixture omitted a required home site and was corrected.
- **B02-C handoff:** See the acceptance trace in REQUIREMENTS.md and the external B02-C review ZIP for source, changes, commands, durations, outcomes and rollback guidance. Synthetic snapshot readiness covers validated supplied input. B03 owns ingestion and freshness integration.
- **Later gates:** B04 solver and independent output validation; B05 WageShield workflow; B06 authenticated API authorization; B08 Gemini integration; B09 benchmark execution.
- **Executor:** Codex, GPT-6 family. Workspace changes remain uncommitted.

## Historical evidence

The committed B02 review package reports 113 local passes, 108 independently reproduced in the planning record, and metadata agreement at 0001. Current B02-C results are recorded separately.

- **Wave 1–3 Evidence:** Python `3.14.3` deps locked (`ortools==9.15.6755`, `fastapi==0.165.2`, `pydantic==2.14.4`); `pytest` 6/6 passed (`test_health.py` 2/2, `test_contracts.py` 4/4); `vitest` 1/1 passed; `tsc -b && vite build` passed; `openapi-typescript` generated `api.d.ts`; `compose.yaml` 4-service build, live `/health` (200), frontend (200), worker/monitor logs, and clean shutdown verified.
- **Accepted GSD Limitations:** `W006` (no phase directories on disk prior to execution) and `W010` (no `gsd-*` agents in global `.gemini/antigravity/agents`; falls back to `general-purpose`).


## B03 integrity correction handoff (2026-12-09)

Baseline fe4df78e61e4ce01722a7ed903db699c2080ad1f with existing uncommitted B03 ingestion work. The correction preserves that starting work and records its own diff separately in the external review archive. Migration 0003 adds reviewed evidence and immutable source bindings without backfilling verification. Operational consumption validates persisted source coverage and invalidates changed regulatory versions. The independent read-only verifier classified all five requested corrections PASS within B03 scope. Authenticated reviewer identity remains the B06 gate. See external B03 correction evidence for exact commands, initial failures, repairs and final results.
