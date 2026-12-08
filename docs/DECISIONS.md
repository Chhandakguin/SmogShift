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
