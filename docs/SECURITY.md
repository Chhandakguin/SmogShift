# SmogShift Security Specification (`docs/SECURITY.md`)

- **Document:** `docs/SECURITY.md` (Version 1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md`
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Sections 22, 43, 45, 52, 53, 68, 69
- **Relevant Decision / Constraint Identifiers:** D74, D78, D82, H01–H07, H32, REL01–REL12

---

## 1. Approved Security Architecture

SmogShift enforces a deterministic, server-side security and trust boundary architecture:
- **Deterministic Authority:** CP-SAT determines feasible assignments within deterministic policy and RegulaGuard eligibility; WageShield computes verified payments; an independent output validator rechecks all candidates; an authorized human approves operational plans.
- **No AI Authority Over Truth:** GenAI (single Gemini copilot) interprets requests and explains validated results; it does not set mathematical, medical, or legal truth, and cannot override constraints, regulations, skills, or payment terms.
- **Immutable Snapshots & Versioning:** Updated inputs (forecasts, regulatory orders, supervisor entries, payment terms) create new immutable snapshots; original data used for previous runs is never overwritten. Approval and actual execution are stored separately.

---

## 2. Authentication & Role-Based Authorization

### Approved Requirements
- **Role-Based Access Control (RBAC):** Server-side authorization checks are required for **supervisor**, **reviewer**, and **approver** roles.
- **UI-API Parity:** Role-based UI controls must be backed by server-side API authorization.

### Pending Approval / Unresolved Details
- **Authentication Mechanism:** An established authentication mechanism is required, but the exact implementation (e.g., JWT, session cookies, OAuth2/OIDC provider) is **pending approval** at the backend foundation stage.

---

## 3. Organization-Level Data Isolation

- **Strict Scoping:** Every record, snapshot, optimization job, approval, and cache lookup must be scoped to its organization.
- **Cross-Organization Access (REL10):** Any cross-organization access attempt must be denied and audited.

---

## 4. Secret Management

- **Environment Variables:** All secrets, API keys (e.g., Gemini API), and database credentials must be supplied via environment variables.
- **No Committed Credentials:** Credentials, tokens, and secrets must never be committed to version control or included in public logs/fixtures.

---

## 5. Import Validation & Untrusted Inputs

- **Upload Validation (REL09):** Enforce file size, file type (CSV/XLSX), and strict Pydantic schema validation on all uploads. Treat all uploaded content as untrusted.
- **Deterministic-First Mapping:** Spreadsheet heading mapping uses deterministic aliases first, then fuzzy matching, then optional GenAI suggestions, followed by user editing, transformed preview, Pydantic validation, and explicit human confirmation.
- **Rejection Rules:** Reject duplicate IDs, unknown references, negative durations, malformed units, circular task dependencies, and inconsistent timezones/overlaps. Do not zero-fill missing forecasts or invent missing wage rates.

---

## 6. Untrusted Regulatory Document Handling

- **Untrusted External Text:** External regulatory pages, PDFs, and prompt text are untrusted inputs.
- **Change Detection & Verification:** Regulatory ingestion (HTTPX, BeautifulSoup, PyMuPDF, SHA-256) detects changes and extracts candidate clauses; human reviewers must verify orders before they take operational effect.
- **No Autonomous Revocation:** AI does not independently revoke official orders, invent exemptions, or declare safety.

---

## 7. GenAI Tool-Call Restrictions

- **Single Copilot, Controlled Tools:** Single Gemini copilot with an explicit tool allowlist and structured output. No autonomous multi-agent product or LangGraph.
- **Allowlisted Tools Only:**
  - `get_plan_metrics(plan_id)`
  - `explain_excluded_task(task_id)`
  - `compare_candidate_plans(run_id)`
  - `request_optimization(snapshot_id)`
  - `evaluate_intervention(intervention_id)`
- **Prohibited Capabilities:** No tools may disable constraints, override regulation, modify verified skills, invent payment terms, or approve operational plans.
- **Server-Side Enforcement:** Validate all tool arguments, permissions, organization scope, job quotas, and side-effect confirmations server-side. Limit tool loops and API timeouts.
- **Structured Output Caveat:** Structured output is not proof of factual correctness; explanations must cite source references and verified numerical outputs.
- **Graceful Degradation (REL02):** Core workflows, metrics, and deterministic explanations must remain available when Gemini is unavailable.

---

## 8. Stale-Plan & Approval Protection

- **Freshness & Revalidation (H32, REL03, REL07, REL08):**
  - New official regulatory orders flag affected plans as stale pending verification.
  - Manual edits require fresh independent validation.
  - Rule version changes during a solve prevent approval of the obsolete result.
  - Stale or invalid plans must be blocked from operational approval at both API and UI layers.

---

## 9. Audit Requirements

- **Audit Trail:** Record actor, action, timestamp, input snapshot version, regulatory version, and approval version for all state-changing and approval actions.
- **Security Events:** Deny and audit cross-organization access attempts (REL10) and unauthorized override attempts.

---

## 10. Worker Privacy Requirements

- **Data Minimization for GenAI:** Send only column headings and schema descriptions to external LLMs where possible; do not send actual private worker records without authorization and necessity.
- **Public Fixtures & Demos:** Use pseudonymous records only in public GitHub/demo datasets. No real medical data or identifiable worker records in public fixtures or public logs.
- **Access Controls:** Restrict access to real worker records and occupational health/restriction flags (H07) to authorized reviewers.

---

## 11. Dependency & Deployment Security Requirements

- **Compute Isolation:** Worker process isolation, execution timeouts, crash recovery (REL04), and transactional integrity (REL11).
- **Storage:** Persistent Docker volume, backups, and migration testing.
- **Pending Security Reviews:** License compatibility (e.g., PyMuPDF, third-party UI assets), specific package versions/lockfiles, and formal security/deployment/resource testing are required before public repository or commercial release.
