# SmogShift Product Requirements Document (PRD)

- **Document:** `docs/PRD.md` (Version 1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** [docs/SmogShift_Cumulative_Design_Record_V5.0.md](SmogShift_Cumulative_Design_Record_V5.0.md)
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Executive record, Sections 1–5, 10, 41, 44–53, 55, 64, 73
- **Relevant Decision / Constraint IDs:** D06, D36, D48, D74, D103, D106; H01–H36 (H27 superseded), F01–F03, S01–S05, V01

---

## 1. Problem Definition & Target Beneficiaries

Outdoor workers in high-pollution regions (with Delhi-NCR construction as the deeply researched regulatory baseline) face severe acute and cumulative PM2.5 occupational exposure, while ad-hoc work stoppages or GRAP restrictions cause abrupt wage losses and uncoordinated project delays.

- **Target Beneficiaries:**
  - **Outdoor Workers:** Reduced worst-case and cumulative occupational PM2.5 exposure, fair exposure distribution, and preserved baseline earnings ($B(x)$).
  - **Site Supervisors / Operations Managers:** Compliant, feasible, exposure-aware daily schedules, counterfactual work-redesign options, and clear audit trails.
  - **Employers / Contractors:** Transparent employer cost ($\Delta\text{Cost}$) and utilization accounting without violating mandatory labor or regulatory protections.

---

## 2. Product Scope & Six Approved Industries

SmogShift is a **regulation-aware, exposure-aware, and wage-aware workforce optimization platform** for all outdoor workforce industries (D06), powered by a single configurable engine (RH05):
1. **Construction** (deeply researched Delhi-NCR GRAP regulatory baseline)
2. **Delivery / Logistics**
3. **Municipal Services**
4. **Security**
5. **Agriculture / Horticulture** (and other outdoor field operations)
6. **Utilities / Infrastructure Maintenance**

*Note:* All six sectors are demonstrated using labelled synthetic scenarios in Round 1 (D36); operational mode for non-Delhi-NCR-construction sectors remains blocked until verified jurisdictional/sector policies are supplied (D48).

---

## 3. Approved Product Modules & Capabilities

1. **Data Preparation & Snapshot Engine:** CSV/XLSX import (with optional AI-assisted column mapping), normalization, validation, and immutable SHA-256-hashed planning snapshots.
2. **Environmental Engine:** Regional air quality forecast ingestion (Open-Meteo / CAMS), half-hour resampling, and shape-based scenario generation (Base, Early/Delayed Shift, Spike, Persistent).
3. **RegulaGuard:** Automated retrieval of official regulatory sources, hash/document-ID change detection, Gemini candidate rule extraction (with citations), mandatory human verification, and deterministic per-slot task eligibility enforcement.
4. **Climate-Resilient Work Backlog:** Rolling 7-day ready-work backlog management, readiness/prerequisite tracking, and non-duplicated advancement into the 1-day solve.
5. **ShiftOpt:** Sparse time-indexed CP-SAT multi-stage lexicographic optimization across adaptive jointly feasible target tuples $(B_k, U_k, T_k)$, producing a sampled approximate Pareto frontier.
6. **WageShield:** Dual-component financial integrity (CP-SAT payment model + independent financial evaluator) tracking capped individual baseline earnings preservation ($B(x) = \sum_i \min(A_i, P_i)$), actual pay, owed guarantees, and employer cost deltas.
7. **Independent Validation:** Standalone schedule reconstruction and verification against all active constraints (H01–H36, F01–F03, S01–S05, V01), exposure, and wages.
8. **Counterfactual Work Redesign:** Bottleneck diagnostics and human-confirmed hypothetical interventions evaluated on copied snapshots.
9. **Hybrid Monitoring & Re-optimization:** Scheduled/manual freshness checks that flag affected plans stale and re-optimize only future/remaining work while freezing completed activity.
10. **GenAI Copilot:** Single Gemini copilot with server-side tool allowlists and structured outputs for grounded explanations and scoped actions.

---

## 4. User Roles & Workflows

- **Supervisor:** Imports workforce/backlog data, creates snapshots, triggers optimization runs, inspects Pareto alternatives, evaluates counterfactual interventions, and reviews stale-plan alerts.
- **Reviewer:** Verifies extracted RegulaGuard candidate rules against official source documents and inspects constraint/validation reports.
- **Approver:** Performs authorized operational plan approval (subject to freshness and mode gates).

---

## 5. Functional & Non-Functional Requirements

### Functional Requirements (Approved)
- Enforce all active hard constraints (H01–H36, excluding superseded H27) with zero mandatory violations in delivered plans.
- Optimize lexicographically: robust aggregate exposure ($Z$) $\rightarrow$ worst daily individual exposure ($M$) $\rightarrow$ cumulative fairness ($F$) $\rightarrow$ capped individual baseline earnings ($B(x)$) and individual income-loss ratio ($G$) $\rightarrow$ task coverage, stability, and incremental employer cost.
- Separate **Simulation Mode** (synthetic records, what-if counterfactuals) from **Operational Mode** (verified policies, freshness-gated approval).
- Core workflows, metrics, and deterministic explanations must remain functional without Gemini.

### Non-Functional Requirements (Engineering Targets — Not Yet Measured)
- Ordinary cached API p95: `< 300 ms`
- Planning acknowledgement p95: `< 1 s`
- Solve latency targets: 5 workers / 5 tasks `< 5 s`; 10/10 `< 15 s`; 20/15 `< 30 s`
- Organization isolation, server-side RBAC, audit logging, and immutable snapshot provenance.

---

## 6. Product Limitations & Non-Goals

- **No medical or safety certification:** Mathematical optimization and knee points do not constitute medical safety thresholds.
- **No autonomous legal/financial authority:** Gemini cannot approve rules, invent exemptions, or approve operational plans; no money movement, insurance underwriting, or automatic compensation approval.
- **No full vehicle/field routing:** Travel respects fixed transition matrices and exposure scope only.
- **No multi-host SQLite or autonomous multi-agent orchestration (LangGraph).**

---

## 7. Simulation vs. Operational-Use Boundaries

- **Simulation Mode:** Uses synthetic fixtures, explicit bounded assumptions, and counterfactual interventions; **never** eligible for operational approval.
- **Operational Mode:** Requires verified regulatory coverage, fresh environmental/regulatory inputs, atomic version checks at approval, and authorized human sign-off.

---

## 8. Acceptance Criteria

- Zero mandatory constraint violations verified by the independent validator on all delivered plans.
- Complete 1-day, 30-minute slot activity-state accounting ($\sum_k p_{i,k,t} = 1$) with no unverified zero-exposure assumptions.
- All six sector fixtures execute end-to-end; RegulaGuard lifecycle, WageShield accounting, and hybrid monitoring pass unit, integration, and E2E gates.

---

## 9. Unresolved Details

- Specific organization authentication mechanism (pending backend foundation).
- Exact numerical recommendation policy and adaptive target budget tuning (Phase 5).
- Finalized DDL, package versions, and license review for third-party UI assets / PyMuPDF.
