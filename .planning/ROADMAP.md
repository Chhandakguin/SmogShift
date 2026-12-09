# SmogShift Roadmap (B00–B10)

### Phase 0: B00 — Pre-foundation & Git Audit
**Status:** Complete
**Goal:** Verify workspace, Git baseline readiness, and authoritative V5.0 specification.

### Phase 1: B01 — Repository Foundation
**Status:** Complete (`B01.1–B01.8` verified)
**Goal:** Establish governance (`AGENTS.md`), extract 13 focused engineering specifications, create initial Git baseline commit (`3f3d16a`), configure private GitHub remote, initialize GSD, and establish technical foundation + Compose runtime.

> **BLOCKING CHECKPOINT (Pre-B02):** Approved and closed (teammate briefing PDF accepted).

### Phase 2: B02 — Backend Core & Database Foundation
**Status:** Complete (`B02-C` accepted: 170 local / 165 independent tests passed, 46 manifest hashes verified)
**Depends on:** Phase 1 (`B01`), Pre-B02 special-file checkpoint
**Goal:** Deliver Round 1 SQLite persistence, validated scheduling inputs, snapshot readiness, import confirmation, six-industry synthetic inputs and organization-scoped data access.

### Phase 3: B03 — Regulatory, Snapshot & Forecast Ingestion
**Status:** Complete (Accepted for simulation-based solver development; operational release gates preserved)
**Depends on:** Phase 2 (`B02`)
**Goal:** Integrate validated snapshots with regulatory ingestion/review and environmental forecast and scenario generation (`docs/FLOWS.md`).

### Phase 4: B04 — CP-SAT Optimization Engine & Independent Validator
**Status:** Complete (Accepted for simulation-based development; operational release gates preserved)
**Depends on:** Phase 3 (`B03`)
**Goal:** Implement deterministic/robust CP-SAT models, `H01–H36`/`F01–F03`/`S01–S05`/`V01`, and independent candidate validation (`docs/OPTIMIZATION.md`, `docs/CONSTRAINTS.md`).

### Phase 5: B05 — WageShield, Backlog & Monitoring Loop
**Status:** Conditionally Accepted (Simulation & clean-install development; `IMP-021`/`IMP-022` & `R01–R06` verified; operational release gates preserved)
**Depends on:** Phase 4 (`B04`)
**Goal:** Implement `D106` capped baseline earnings preservation, `BPR`/`WPR`, 7-day work backlog, and monitoring/reoptimization loop.

### Phase 6: B06 — API Layer & Authenticated Authorization
**Status:** Pending
**Depends on:** Phase 5 (`B05`)
**Goal:** Implement approved REST endpoints and authenticated organization authorization (`docs/API.md`, `docs/SECURITY.md`).

### Phase 7: B07 — Frontend UI
**Status:** Pending (Awaiting Google Stitch Design System Approval)
**Depends on:** Phase 6 (`B06`)
**Goal:** Implement independent frontend UI per approved `docs/DESIGN_SYSTEM.md`.

### Phase 8: B08 — End-to-End Integration, Gemini AI & Security Testing
**Status:** Pending
**Depends on:** Phase 7 (`B07`)
**Goal:** Execute end-to-end integration, Gemini AI grounding/integration, and security acceptance tests (`docs/TESTING.md`).

### Phase 9: B09 — Benchmark Suite & Ablation Execution
**Status:** Pending
**Depends on:** Phase 8 (`B08`)
**Goal:** Execute frozen benchmark protocol (`B1`–`B3`, `AB01`–`AB07`, 7-day simulation) and record evidence (`docs/BENCHMARKS.md`).

### Phase 10: B10 — Final Verification, Documentation & Release Readiness
**Status:** Pending
**Depends on:** Phase 9 (`B09`)
**Goal:** Finalize verification, release gates, and documentation readiness.
