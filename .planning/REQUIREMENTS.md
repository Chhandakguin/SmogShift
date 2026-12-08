# SmogShift Requirements Traceability

**Source Authority:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md` (Sections 1–74, D01–D111, D106 amendment).

## Requirement Families
- **Product Scope & Six Industries:** `docs/PRD.md` (Construction, Delivery/Logistics, Sanitation/Waste, Event/Outdoor Services, Agriculture/Horticulture, Utilities/Infrastructure Maintenance).
- **Architecture & Process Boundaries:** `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/FLOWS.md` (FastAPI backend, optimization worker, monitoring process, independent frontend, SQLite Round 1).
- **Data Schema:** `docs/DATABASE.md` (30 core logical entities, immutable snapshots, `H31` activity states, `D106` capped baseline earnings, per-stage solver results).
- **Optimization & Constraints:** `docs/OPTIMIZATION.md`, `docs/CONSTRAINTS.md` (`H01–H36` with `H27` superseded and `H36` proposed, `F01–F03`, `S01–S05`, `V01`, `BPR`/`WPR`, `no-recommendation` policy).
- **Benchmarks & Validation:** `docs/BENCHMARKS.md` (B1 Greedy, B2 Deterministic CP-SAT, B3 Robust CP-SAT, `AB01–AB06`, 7-day sequential simulation).
- **Security, Testing & Governance:** `docs/SECURITY.md`, `docs/TESTING.md`, `docs/CODE_STYLE.md`, `docs/DECISIONS.md`.
- **Design System (Preliminary):** `docs/DESIGN_SYSTEM.md` (pending Google Stitch exploration and human approval).
