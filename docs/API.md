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


## B06 v1 transport contract (IMP-023, approved 2026-12-10)

The pending authentication/interface items above are superseded for B06 by IMP-023. `/openapi.json` is the executable contract; `docs/openapi.json` is its exported frontend handoff.

- HTTP bearer opaque tokens are provisioned server-side via `api.security.provision_credential`; only SHA-256 hashes are stored, with actor, organization, role set, expiry and revocation. No public login/issuance endpoint. Supply secrets through protected server configuration; never use organization/role headers for authority.
- Supervisor: imports, snapshots, run submission/cancellation, confirmed interventions. Reviewer: independent plan revalidation, regulatory evidence/review/refresh. Approver: operational approval attempts. Authorized roles may poll scoped jobs and read validated plans/WageShield.
- POST jobs require `Idempotency-Key` (1–128 visible ASCII characters), scoped to organization and operation. Equal requests replay the same job; different content returns 409. At most four active jobs per organization.
- Imports use JSON with filename, base64 content, kind, explicit mapping confirmation and review token. CSV/XLSX limits: 2 MB compressed/input, 20 MB expanded XLSX, 5,000 rows, 100 columns; total HTTP body 4 MB.
- Snapshots include typed optimization inputs, SolverPolicy, exact scenario-set identity, mode/seed/budget and optional reviewed execution prefix. Budget is at most the approved 30-second reference.
- `POST /planning/runs` returns 202; `/planning/runs/{job_id}` polls all job kinds. `/planning/runs/{job_id}/plans` exposes only independently validated optimization candidates. `/planning/runs/{job_id}/cancel` fences an active owner.
- `GET /plans/{plan_id}/wageshield` returns projected owed/actual/capped earnings separately. It is not an actual payroll execution endpoint.
- `POST /regulations/reviews` derives actor and time from the authenticated server context. `POST /regulations/refresh` queues official-source retrieval for a scoped site/document and never verifies changed text automatically.
- Interventions require confirmation and create a hypothetical child snapshot with parent/intervention lineage. They never enter normal plan approval.
- Errors use `{ "error": { "code": "...", "message": "..." } }`; 401 unauthenticated, 403 role denial, 404 absent or other-tenant resource, 409 domain/stale/idempotency conflict, 413 size, 422 schema, 429 active-job quota.
- Accepted mathematical services emit simulation-only candidates. `/plans/{plan_id}/approve` therefore rejects them even for approvers. Enabling operational solver output requires a separate approved release; this API does not reopen prior mathematics.
- The worker claims a 120-second fenced lease, retries expired claims at most twice, and supervises a child process with a 90-second hard timeout. No CP-SAT runs inside FastAPI.
