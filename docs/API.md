# SmogShift API Specification

- **Document:** `docs/API.md` (Version 1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** [docs/SmogShift_Cumulative_Design_Record_V5.0.md](SmogShift_Cumulative_Design_Record_V5.0.md)
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Sections 43, 45, 51–53, 55
- **Relevant Decision / Constraint IDs:** D48, D74; H01–H36

---

## 1. Approved Endpoint Registry

| Method & Route | Responsibility |
|---|---|
| `POST /imports/validate` | Validate proposed imported workforce/task/backlog records (CSV/XLSX) |
| `POST /planning/snapshots` | Create a validated, canonicalized, SHA-256-hashed immutable snapshot |
| `POST /planning/runs` | Enqueue an optimization job and return a job identifier (non-blocking) |
| `GET /planning/runs/{id}` | Retrieve scoped job status, progress, and solver/validation state |
| `GET /planning/runs/{id}/plans` | Return independently validated candidate plans for a completed/partial run |
| `POST /plans/{id}/validate` | Revalidate a candidate plan against pinned snapshot inputs |
| `POST /plans/{id}/approve` | Authorized operational approval, subject to freshness and mode gates |
| `POST /interventions/evaluate` | Submit a human-confirmed hypothetical intervention on a copied snapshot |
| `POST /copilot/message` | Controlled natural-language interaction via Gemini tool allowlists |
| `POST /regulations/refresh` | Trigger retrieval of potential official regulatory changes for human review |

---

## 2. Authentication, Authorization & Isolation Requirements

- **Server-Side Authorization:** Enforced on every job, plan, snapshot, and cache lookup.
- **Organization Isolation:** Every record and query is strictly scoped to the authenticated organization.
- **Role-Based Access Control (RBAC):** Distinct `supervisor`, `reviewer`, and `approver` roles. Operational plan approval (`POST /plans/{id}/approve`) and regulatory rule verification are restricted to authorized roles.
- **Untrusted Inputs:** Uploaded files and external regulatory/prompt text are treated as untrusted; enforce size, type, and Pydantic schema validation.

---

## 3. Intended Request, Response & Job Semantics

- **Job Submission & Polling (`POST /planning/runs`, `GET /planning/runs/{id}`):**
  - Returns immediate job acknowledgement (proposed HTTP `202`) with a `job_id`.
  - Supports idempotency keys scoped to organization and operation.
  - Polling returns application job status (`queued`, `running`, `completed`, `partial`, `failed`, `cancelled`) separately from CP-SAT solver status (`OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `UNKNOWN`, `MODEL_INVALID`).
- **Candidate Retrieval (`GET /planning/runs/{id}/plans`):**
  - Returns only independently validated candidates (including validated incumbents on `partial` completion), with per-stage objective values, bounds, and Pareto comparisons.
- **Validation & Approval (`POST /plans/{id}/validate`, `POST /plans/{id}/approve`):**
  - Approval atomically compares current applicable input versions (environmental, regulatory, workforce); if stale or in `simulation` mode, approval is rejected.
- **Interventions (`POST /interventions/evaluate`):**
  - Requires human confirmation; copies the original snapshot (retaining `parent_snapshot_id` and `intervention_id`) and marks outputs hypothetical (non-promotable).
- **Copilot & Regulatory Refresh (`POST /copilot/message`, `POST /regulations/refresh`):**
  - Copilot executes only allowlisted server-side tools (`get_plan_metrics`, `explain_excluded_task`, `compare_candidate_plans`, `request_optimization`, `evaluate_intervention`).
  - Regulatory refresh retrieves official sources and extracts candidate rules for human review; it never auto-approves legal state.

---

## 4. Error, Stale-State & Failure Semantics

- **Stale State:** New/unresolved regulatory orders or expired environmental freshness immediately flag affected plans as `stale` and block operational approval.
- **Infeasibility / Unknown:** `INFEASIBLE` is reported relative to encoded constraints (never relaxed); `UNKNOWN` preserves prior validated incumbents.
- **Gemini / Monitor Outages:** Core endpoints remain operational without Gemini; monitor outages expose explicit unverified/stale freshness indicators.

---

## 5. Unresolved Interface Details (Pending Sequential Foundation)

- Exact authentication mechanism (e.g., JWT/OAuth2 token format and endpoints).
- Finalized JSON request/response Pydantic schemas and field names for each route.
- Exact HTTP status codes (beyond proposed `202` for `POST /planning/runs`) and standardized error-envelope structure.
- Pagination, filtering, and rate-limiting parameters.
