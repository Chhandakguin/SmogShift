# SmogShift Code Style & Engineering Conventions (`docs/CODE_STYLE.md`)

- **Document:** `docs/CODE_STYLE.md` (Version 1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md`
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Sections 19, 41, 42, 47, 54, 55, 56, 63
- **Relevant Decision / Constraint Identifiers:** D73, D79, D80, D81, D84

---

## 1. Modular Architecture & Repository Cleanliness

### Approved Requirements
- **Modular Structure:** Organize code by domain responsibility (`core/`, `data/`, `environment/`, `regulations/`, `backlog/`, `optimizer/`, `finance/`, `validation/`, `services/`, `copilot/`, `database/`, `api/`, `worker/`, `monitoring/`, `frontend/`, `benchmarks/`, `tests/`).
- **Consolidation Allowed:** Related files may be consolidated as long as contracts and testability are preserved; do not create empty modules merely to match the proposed tree.
- **Repository Cleanliness:** Avoid unnecessary files, unused abstractions, and duplicate documentation.

---

## 2. Python & TypeScript Conventions

### Established Requirements
- **Python (Backend & Solver):**
  - Strict input, job, and output contracts using `Pydantic`.
  - Linting and formatting enforced via `Ruff`.
  - Type annotations required on public functions, contracts, and service boundaries.
- **TypeScript (Frontend):**
  - Typed SPA using `React`, `TypeScript`, and `Vite`.
  - Client-side form/schema validation using `Zod` and `React Hook Form`.
  - Linting enforced via `ESLint`.

### Proposed Conventions (Awaiting Approval)
- Exact `Ruff` rule sets, `mypy`/`pyright` strictness levels, and `ESLint`/`tsconfig.json` compiler flags will be frozen at the sequential foundation stage.

---

## 3. Mathematical Comments, Constraint IDs & Units

- **Mathematical Intent & Units:** Comments must explain non-obvious logic, mathematical intent, physical/monetary units (e.g., $\mu\text{g/m}^3$, minutes, slots, INR), and constraint/decision IDs (e.g., `H01`–`H36`, `F01`–`F03`, `D106`).
- **Integer Scaling:** CP-SAT models require integer scaling; document scaling factors and rounding/truncation rules explicitly in code comments.
- **No Silent Formula Changes:** Never silently modify approved mathematical formulas or relax hard constraints.

---

## 4. Error Handling & Reliability

- **Explicit Failure Modes:** Never silently swallow errors or zero-fill missing environmental/wage/history data.
- **Graceful Degradation:** External service failures (Open-Meteo/CAMS, Gemini API) must degrade safely with explicit status indicators.
- **Transactional Integrity:** Database writes and job state transitions must preserve transactional integrity.

---

## 5. Dependency Hygiene

- **No Unauthorized Installations:** Do not add packages or dependencies without explicit human approval.
- **Lockfiles & Licensing:** Specific package versions, lockfiles, and license compatibility (e.g., `PyMuPDF`, third-party UI assets) must be verified before public or commercial release.

---

## 6. Test Conventions & Documentation Cross-Referencing

- **Test Organization:** Separate `tests/unit/`, `tests/integration/`, `tests/constraint_cases/`, and `tests/e2e/`.
- **Traceability:** Every constraint test must reference its `H`/`F`/`S`/`V` identifier.
- **Documentation Integrity:** Preserve existing comments and docstrings unrelated to a change. Cross-reference `docs/SmogShift_Cumulative_Design_Record_V5.0.md` for all architectural and mathematical truth.
