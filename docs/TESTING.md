# SmogShift Testing & Verification Specification (`docs/TESTING.md`)

- **Document:** `docs/TESTING.md` (Version 1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md`
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Sections 37, 52, 56, 63, 68, 69, 70, 71
- **Relevant Decision / Constraint Identifiers:** D84, D85, D108, D109, H01–H36 (H27 superseded), F01–F03, S05, V01, REL01–REL12

---

## 1. Approved Testing Tools

| Layer | Approved Tools | Purpose |
|---|---|---|
| Unit / Constraint | `Pytest`, `Hypothesis` | Constraint logic, wage guarantees, property-based edge cases |
| API / Integration | `HTTPX`, `TestClient`, `Pytest` | Input validation, job scope, persistence, migrations, stale approval |
| Frontend Unit | `Vitest`, `React Testing Library` | Disabled invalid approval, unknown coverage, polling states |
| Browser E2E | `Playwright` | Full user journey from import to WageShield and blocked invalid approval |
| Quality / CI | `Ruff`, `ESLint`, `GitHub Actions` | Linting and reproducible checks on commits and PRs |
| Accessibility / Performance | `Lighthouse`, `Playwright` | Keyboard navigation, responsive layout, performance |
| Optional Load | `Locust` | Concurrent requests and resource contention (after correctness) |

---

## 2. Test Pyramid & Scope

- **Unit & Property-Based Tests:**
  - Every active constraint (`H01`–`H36`, with `H27` superseded), dominance/duplicate check (`V01`), and objective (`F01`–`F03`, `S05`) requires positive, negative, and boundary test cases with traceability to its enforcement layer.
  - `Hypothesis` generates wage arrangements and scheduling edge cases.
- **Integration & API Tests:**
  - Validate input rejection, organization scoping, database migrations, transactional integrity, job idempotency, and stale-plan approval blocking.
- **End-to-End (E2E) Browser Tests:**
  - Full journey: upload CSV/XLSX -> verify mappings -> load forecast and rules -> submit optimization job -> compare validated schedules -> inspect WageShield and what-if planner -> attempt blocked invalid approval -> verify stale-state handling.
- **Research Evaluation:**
  - Controlled benchmark experiments, comparator tracks, ablations, and 7-day longitudinal evaluations are governed by `docs/BENCHMARKS.md`.

---

## 3. Independent Validation Requirements

- **Three-Layer Validation:** Input validation -> CP-SAT model -> Independent output validation.
- **Recomputation from Source:** The independent validator must reconstruct assignments and metrics directly from the immutable input snapshot and exported assignments—never trusting solver objective values alone.
- **Universal Coverage:** Validate every candidate, including greedy baselines and manually edited plans, before recommendation.
- **Truthful Statuses:** Track `OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `UNKNOWN`, and `MODEL_INVALID` separately; never label `UNKNOWN` as `INFEASIBLE` or `FEASIBLE` as `OPTIMAL`.

---

## 4. Numerical & Wage Calculation Verification

- **Integer Scaling & Precision:** Verify integer scaling and numerical precision safeguards (Section 63).
- **Payment Integrity (`H23`–`H25`, `H34`):**
  - Verify zero owed-pay calculation shortfalls.
  - Ensure wage guarantees are applied as minimums, not double-counted (e.g., `H34`: INR 600 guarantee on INR 600 earnings yields INR 600, not INR 1200).
  - Test `H25` using the amended capped individual livelihood preservation target (`D106`).
  - Ensure missing wage information produces an incomplete financial result rather than an invented rate.

---

## 5. Job Lifecycle, Failure Recovery & Regulatory Freshness Tests

All 12 reliability scenarios (`REL01`–`REL12`) must be tested:
- **Environmental API Failure (`REL01`):** Label simulation fallback or block affected operational planning.
- **Gemini Unavailable (`REL02`):** Deterministic core and explanations remain available.
- **Regulatory Freshness (`REL03`, `REL08`, `H32`):** New official order flags affected plans stale pending verification; rule version changes during solve prevent approval of obsolete results.
- **Worker Crash & Restart (`REL04`, `REL12`):** Record failure, keep API responsive, persist snapshots/jobs/audit history, and recover orphaned jobs safely.
- **Idempotency & Timeouts (`REL05`, `REL06`):** Duplicate planning requests are handled idempotently; time-limited solves preserve independently validated incumbents with truthful status.
- **Manual Edits & Transactional Integrity (`REL07`, `REL11`):** Manual edits require fresh validation; interrupted writes preserve transactional integrity.

---

## 6. Security Acceptance Checks

- **Organization Isolation (`REL10`):** Verify cross-organization access is denied and audited.
- **Upload Limits (`REL09`):** Verify oversized or malformed spreadsheets are safely rejected.
- **Role-Based Authorization:** Verify supervisor, reviewer, and approver boundaries are enforced server-side.

---

## 7. GenAI Grounding & Unauthorized-Action Tests

- **Proposed Evaluation Suite (100 Cases):**
  - Spreadsheet mapping (20), Grounded plan explanations (15), Regulatory extraction (10), Natural-language planning requests (10), Intervention explanations (10), Unauthorized override attempts (15), Prompt injection / untrusted document (10), Missing information (10).
- **Evaluation Criteria:** Schema validity, mapping accuracy, numerical consistency, source grounding, tool-call validity, authorization rejection, uncertainty disclosure, and graceful degradation.
- **Separation of Concerns:** Separate the model's attempted unauthorized action from the application successfully blocking it. Human reviewers and deterministic checks establish expected outcomes; another LLM is not the sole mathematical or legal judge.

---

## 8. Mandatory Release Gates

1. Zero detected mandatory constraint violations in delivered schedules.
2. Every delivered candidate independently validated.
3. Applicable prohibition cases pass.
4. Zero verified owed-pay calculation shortfalls.
5. No unknown-as-zero handling.
6. Invalid and stale approvals blocked.
7. Organization isolation tests pass.
8. Six valid reference fixtures execute on the common engine.
9. Gemini outage does not disable core workflows.
10. Reproducible, documented startup.

*Note: These are software test gates, not real-world safety guarantees. Negative research outcomes (e.g., robustness, fairness, backlog utility, employer economics, runtime/scalability) must be reported truthfully.*

---

## 9. Repair-Cycle Limits & Evidence-Based Reporting

- **Repair-Cycle Limit:** Maximum of **3 repair cycles** per persistent failure; if a failure persists after 3 attempts, stop and escalate/report the blocker.
- **No Weakened Tests or Fabricated Results:** Never relax hard constraints, weaken valid assertions, or fabricate benchmark/test outputs. Report only directly observed test outcomes, exact scope, and any failures.
