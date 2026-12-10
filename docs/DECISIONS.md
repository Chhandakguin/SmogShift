# SmogShift Implementation Decision Register (`docs/DECISIONS.md`)

- **Document:** `docs/DECISIONS.md` (Version 1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md`
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Sections 13, 24, 39, 57, 73, and `AGENTS.md`
- **Relevant Decision / Constraint Identifiers:** D01–D111 (referenced in V5.0), `IMP-001`+ (for future implementation decisions)

---

## 1. Relationship to V5.0 Decision Register (D01–D111)

This register **does not duplicate** decisions `D01`–`D111`. Their authoritative definitions reside in `docs/SmogShift_Cumulative_Design_Record_V5.0.md`:
- **Phase 1 (`D01`–`D25`):** Section 13
- **Phase 2 (`D26`–`D46`):** Section 24
- **Phase 3 (`D47`–`D72`):** Section 39
- **Phase 4 (`D73`–`D87`):** Section 57
- **Phase 5 (`D88`–`D111`):** Section 73

---

## 2. Implementation Decision Record Format (`IMP-XXX`)

All future approved implementation-level decisions (e.g., auth mechanism, package versions, DDL choices, API endpoint schemas) must use `IMP-` identifiers and follow this format:

- **Decision ID:** `IMP-XXX`
- **Date:** `YYYY-MM-DD`
- **Status:** `proposed` | `approved` | `superseded` | `rejected`
- **Problem and rationale:** Why the decision is needed.
- **Alternatives considered:** Options evaluated.
- **Selected approach:** Chosen implementation path.
- **Applicable V5.0 references:** Section numbers and `D`/`H`/`F`/`REL` IDs.
- **Proposed by:** Agent or human author.
- **Model identifier (when available):** Exact model ID if AI-proposed.
- **Human approval evidence:** Explicit sign-off reference (never fabricated).
- **Affected modules:** Files or packages impacted.
- **Verification requirements:** Tests or gates required to verify.
- **Git commit reference (when available):** Commit hash if committed.

---

## 3. Established Implementation-Governance Decisions

*(Derived from approved `AGENTS.md` governance and V5.0; no fabricated timestamps, model IDs, or commit hashes.)*

### `IMP-001` — V5.0 Specification Supremacy & Amendment Precedence
- **Status:** `approved`
- **Problem and rationale:** Prevent drift between derived engineering docs, code, and the master specification.
- **Selected approach:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md` is the single source of truth; Sections 58–74 and `D106` supersede conflicting earlier proposals.
- **Applicable V5.0 references:** Sections 13, 24, 39, 57, 58–74, `D106`; `AGENTS.md` Rules 1–5.
- **Human approval evidence:** Established in `AGENTS.md`.
- **Affected modules:** All documentation and implementation modules.
- **Verification requirements:** All derived specs and PRs must trace to V5.0.

### `IMP-002` — Execution Gates, Concurrency & Repair Limits
- **Status:** `approved`
- **Problem and rationale:** Prevent runaway agent loops, file conflicts, and unapproved scope changes.
- **Selected approach:** Require human sign-off before implementation and phase advancement; cap concurrent implementation agents at 3 plus 1 independent verifier with exclusive file ownership; cap repair cycles at 3 per persistent failure; prohibit nested GSD/swarm orchestration.
- **Applicable V5.0 references:** Section 56; `AGENTS.md` Rules 6–11.
- **Human approval evidence:** Established in `AGENTS.md`.
- **Affected modules:** Development workflow and orchestration.
- **Verification requirements:** Independent verifier sign-off and bounded repair logs.

### `IMP-003` — Environment, Dependency & Git Boundaries
- **Status:** `approved`
- **Problem and rationale:** Maintain reproducible environments and prevent unauthorized mutations.
- **Selected approach:** Prohibit unauthorized dependency installations, Git commits, merges, pushes, or deployments; use `npm.cmd`/`codex.cmd` on Windows PowerShell where required; preserve all security/sandbox boundaries.
- **Applicable V5.0 references:** Section 42; `AGENTS.md` Rules 12–16.
- **Human approval evidence:** Established in `AGENTS.md`.
- **Affected modules:** Repository, CI/CD, and local environment.
- **Verification requirements:** Clean `git status` / diff review before acceptance.


---

## B03 Implementation Decisions
- **IMP-004 (2026-12-08, Approved):** Open-Meteo `httpx` client uses `connect=5s`, `read=10s`, `write=5s`, `pool=5s`, max `2` retries, `30s` overall budget; mocked/offline CI.
- **IMP-005 (2026-12-08, Approved):** CAQM ingestion supports official HTML/PDF retrieval, SHA-256 hashing, extraction, and human-verified JSON rules (`B08` handles Gemini extraction).
- **IMP-006 (2026-12-08, Approved):** Freshness TTL defaults: forecast refresh `30 min` / max unchecked age `2h`; regulatory refresh `15 min` / max unchecked age `1h` (publication age is not staleness).
- **IMP-007 (2026-12-08, Approved):** `S01–S05` are soft objectives, not scenario IDs; `H36` retains proposed status; `B03` prepares inputs and `B04` enforces solver constraints.


## B03 integrity repair and migration 0003 approval (2026-12-09)

User approved additive migration 0003 after schema-gap inspection against V5.0 section 45 and H32. Preserve migrations 0001 and 0002 and historical rows. Persist append-only regulatory review evidence, explicit jurisdiction/site/time coverage, conditional-permission outcomes, supersession/revocation relationships and immutable operational source bindings. Unsupported historical snapshots require new reviewed bindings before operational use.

Candidate ingestion stores pending documents and activations. Explicit review records capture reviewer identity, evidence reference, document hashes, rule outcomes and per-slot coverage, then derive eligibility from persisted rules. B06 owns authenticated reviewer authorization. Operational consumption checks persisted forecast coverage, exact scenario coefficients, source versions, current regulatory registry and reviewed eligibility. A changed jurisdiction registry conservatively requires reassessment. Synthetic simulations retain the accepted B02-C entry point.

Authorization covers this integrity correction only. B04 advancement and Git publication require separate approval.


---

## B04 Implementation Decisions
- **IMP-008 (2026-12-09, Approved):** Codex is authorized for the B04 mathematical core and will be invoked directly by the human (not via `codex.cmd` from Antigravity).
- **IMP-009 (2026-12-09, Approved):** V5.0 exposure scaling uses concentration $\times 10$ (tenths $\mu\text{g/m}^3$), multiplied by slot minutes (`30`), and divided by `600` for $\mu\text{g}\cdot\text{h/m}^3$.
- **IMP-010 (2026-12-09, Approved):** Configurable `30s` reference job budget: target discovery `6.0s`, exposure `12.0s`, fairness `7.5s`, refinement and validation `4.5s`; uses adaptive target-tuple search $\theta_k = (B_k, U_k, T_k)$, not ordinary bisection.
- **IMP-011 (2026-12-09, Approved):** Preserve lexicographic objective hierarchy; stable candidate IDs only order equivalent plans; no automatic recommendation without an approved policy.
- **IMP-012 (2026-12-09, Approved):** Preserve `H27` superseded and `H36` proposed status.


## B04 Wave 1 companion policy and reserve approval

The user approved a versioned typed SolverPolicy alongside accepted B02-C inputs, explicit missing/disabled/authorized policy states, immutable input/policy/run binding and reproducibility hashes. Unsupported financial formulas and missing applicable mandatory policies must reject the solve. Synthetic policy evidence remains simulation-only. H11 nonexclusive qualification counts and H30 exclusive simultaneous roles remain separate. H24 requires explicit approved finite alternative work. H27 remains superseded and H36 remains a proposed identifier.

The approved reference allocation is 6 seconds discovery, 12 seconds exposure, 7.5 seconds fairness and financial refinement, 3 seconds operational refinement and 1.5 seconds reserved for independent validation. The hierarchy follows V5.0: Z, M (F02), F (F01 with H33), capped B(x), G (F03), then S01 through S05. Candidate IDs identify equivalent schedules and cannot select a recommendation.

Implementation uses time-expanded occupational paths for supported travel, waiting, rest and task exposure. The initial executable pay formula is explicitly verified hourly pay with a guarantee floor and separately evidenced additive allowance, rounded once per worker using the supplied rounding rule. Other financial formulas reject. The typed policy supplies a meaningful discovery floor, per-scenario eligibility, attendance, rest locations, team skills, segment limits, exposure/outdoor policies, preferences, overtime and remaining backlog demand.

SolveRequest stores canonical input and policy JSON. The fingerprint includes settings, the mathematical engine version and OR-Tools version. Wave 1 produces internal candidates marked pending independent validation and exposes no deliverable candidates. Wave 2 owns independent validation and release eligibility. B05 WageShield lifecycle and workflow remain outside this implementation.


## B04 persistence integrity repair — approved 0004 (2026-12-09)

User authorized narrow migration 0004 for stage metadata, SKIPPED status and immutable request/policy bindings. Preserve 0001–0003 and all historical earnings; missing historical stage metadata remains NULL and old runs receive no invented binding. The implementation retains full request JSON (including SolverPolicy), engine/OR-Tools versions, exact persisted scenario/coefficient manifests and execution evidence. Restore a pre-upgrade backup for rollback; downgrade refuses to discard evidence.

H23 persistence maps guaranteed pay to owed pay and actual candidate earnings to projected retained pay; the existing generated D106 column supplies the per-worker cap. All-scenario evaluation remains separate from deterministic objectives. Adaptive alternatives are Pareto-filtered only within matching targets. Named stages retain floating bounds and exact elapsed seconds; the plan has no ambiguous scalar lexicographic bound. UNKNOWN after an incumbent remains a feasible plan, not an optimal result.

Persistence uses an atomic savepoint and leaves commit/rollback to the caller. Candidate-only calls record unknown solve timing; a supplied SolveResult retains discovery and every target attempt, with timing/status consistency checks. The legacy integer time-limit field stores the ceiling; immutable request JSON retains the exact budget. No mathematical modules, operational gates or B05 scope changed in this repair.


---

## B05 Implementation Decisions
- **IMP-013 (2026-12-09, Approved):** Forecast polling `30 min`, regulatory polling `15 min`, configurable PM2.5 material-change threshold `25 µg/m³` (preserving existing TTLs); relevant regulatory or mandatory eligibility changes trigger reassessment independently.
- **IMP-014 (2026-12-09, Approved):** Preserve V5.0 intervention catalog (shift windows, suitable zones, genuine backlog, permissible deadlines, verified paid suspension); no invented exposure reductions.
- **IMP-015 (2026-12-09, Approved):** Reuse B04 cross-target metrics and validation; no automatic recommendation.
- **IMP-016 (2026-12-09, Approved):** Future-only reoptimization preserves actual execution, realized exposure, earned pay, worker location, and remaining demand (not merely past planned assignments).
- **IMP-017 (2026-12-09, Approved):** Explicitly enforce non-hourly financial policy boundaries, ledger idempotency, backlog conservation (`H24`/`H36` proposed), and projected vs. realized outcome separation.
- **IMP-018 (2026-12-09, Approved):** Authorize migration `0005_b05_execution_monitoring.py` for `task_executions`, `worker_slot_executions`, `tasks.scheduled_date`/`original_demand_minutes`, `disruption_ledger` transition evidence & `realized_income_gap_paise`, and durable `monitoring_jobs` (no fabricated backfill).
- **IMP-019 (2026-12-09, Approved):** Future-only contracts must cover all historical states, realized exposure/pay, remaining demand, boundary location, and accumulated work/rest state.
- **IMP-020 (2026-12-09, Approved):** Non-hourly policies require explicit daily entitlement, attributable salaried amount, and verified piece-rate output rules; unknown terms reject (no automatic proration or invented formulas).
- **IMP-021 (2026-12-09, Approved):** Introduce versioned `ExecutionPrefixContract` (`execution-prefix-v1`) bound to verified execution evidence and canonical `SolveRequest.fingerprint` (preserving migration `0005`), carrying explicit horizon/date, `travel_end_zone_id`, boundary work/rest state, `remaining_demand_slots`, and decomposed realized earnings (`realized_productive_pay_paise`, `applied_guarantee_paise`, `applied_allowance_paise`), plus explicit `daily`/`salaried`/`piece` non-hourly rules (rejecting `unknown`/incomplete evidence).


### IMP-019–021 mathematical integration implementation notes

ExecutionPrefixContract is mandatory at the future-only monitoring entry point and is serialized immutably into SolveRequest via with_execution_prefix. Its request_fingerprint identifies the base request; the resulting candidate binds to the fingerprint including the canonical prefix. Horizon/date, exact worker/slot coverage, remaining task demand and boundary location/work/rest are checked before construction. Historical work, outdoor-work and completed-rest classifications are explicit evidence, not reinterpreted using new policies. Migration 0005 is preserved; its records alone do not supply the complete companion evidence.

CP-SAT fixes all historical activity states, task assignments, roles and locations, starts future paths at the actual boundary, and conserves remaining task slots. Historical exposure is added once to every future scenario; historical earnings are not recomputed from new rates. New eligibility, attendance, staffing/resource/location rules apply to future slots. Work/exposure limits use remaining allowance after realized usage (zero additional allowance when historical usage already exceeds a newly applicable limit); old violations are not erased or treated as new permissions. Completed historical rest is not reopened under a new minimum. Completed tasks retain completion credit; partial tasks receive completion credit only when their remainder is completed. Stability/preferences/interruptions measure future choices, with historical continuity preserved.

Explicit daily entitlement is settled once on an attended day; explicit salaried attributable pay is not prorated. Piece projections require verified per-task worker-slot output coefficients and a rate; projected output remains separate from realized productive pay/verified output. Unsupported, incomplete or conflicting financial terms reject. Total actual pay preserves prior productive-plus-applied-guarantee credit, applies the owed floor once, and uses the larger of already-applied and authorized total allowance; D106 continues to cap only preservation metrics. These are simulation contracts, not B06 authenticated verification.


- **IMP-022 (2026-12-09, Approved):** User explicitly authorized additive migration 0006 and evidence/lease contracts for the final bounded B05 escalation: organization-scoped execution FKs; immutable reviewed execution/earnings evidence; source-bound monitoring events and fenced leases; reviewed per-worker suspension entitlements and backlog releases. Preserve 0001–0005 and accepted mathematics. Historical records receive no fabricated verification/binding; unsafe existing FK data blocks upgrade pending reconciliation. B06 authentication and operational approval remain excluded. Rollback requires restoring a pre-upgrade backup rather than deleting evidence.


## IMP-023 — B06 authenticated API foundation (2026-12-10, Approved)

User approved server-provisioned opaque bearer tokens, stored as hashes bound to actor, organization, roles and expiry; no public issuance endpoint or new dependencies. Additive migration 0007 provides durable API jobs, operation-scoped idempotency, immutable audit events and snapshot/request/intervention lineage. Typed OpenAPI includes WageShield reads and reviewer-only regulatory evidence submission. Preserve 0001–0006 and accepted solver/services. Solves execute only in the isolated worker; only independently validated simulation results are exposed. Existing simulation and operational approval gates remain enforced. Restore a pre-upgrade backup for rollback; do not discard historical audit evidence.
