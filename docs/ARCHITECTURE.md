# SmogShift System Architecture

- **Document:** `docs/ARCHITECTURE.md` (Version 1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** [docs/SmogShift_Cumulative_Design_Record_V5.0.md](SmogShift_Cumulative_Design_Record_V5.0.md)
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Sections 10, 41–43, 47, 52–55
- **Relevant Decision / Constraint IDs:** D48, D74, D104; H01–H36

---

## 1. Approved Technology Stack

| Layer | Approved Technology | Purpose |
|---|---|---|
| Core & Solver | Python, Google OR-Tools CP-SAT | Shared optimization/service package, integer constrained scheduling |
| Data & Contracts | Pandas, NumPy, OpenPyXL, Pydantic | Transformations, CSV/XLSX import, strict schema validation |
| Database | SQLite, SQLAlchemy, Alembic | Persistence, ORM, migrations (PostgreSQL-compatible design) |
| API & HTTP | FastAPI, HTTPX | REST contracts, external retrieval, API testing |
| Environment & Regs | Open-Meteo / CAMS, BeautifulSoup, PyMuPDF, SHA-256 | Regional forecasts, official page/PDF extraction, change detection |
| GenAI | Gemini API, Google Gen AI SDK | Controlled tool calls and grounded explanations |
| Scheduler | Dedicated Python scheduler (APScheduler proposed) | Singleton periodic monitoring |
| Frontend | React, TypeScript, Vite, Tailwind CSS, shadcn/ui, Lucide, Motion | Typed SPA, responsive design system |
| Charts & State | Plotly.js / react-plotly.js, TanStack Query & Table, React Router, RHF, Zod, Sonner | Visualizations, polling, routing, forms |
| Testing & CI | Pytest, HTTPX/TestClient, Hypothesis, Vitest, RTL, Playwright, Ruff, ESLint, GitHub Actions | Full test pyramid, linting, CI |
| Deployment | Docker Compose | Reproducible multi-process local/single-host deployment |

---

## 2. Process Boundaries & Deployment Topology

SmogShift uses a **modular backend + isolated worker** architecture coordinated via Docker Compose:
1. **Frontend (`frontend/`):** Independent React + TypeScript + Vite SPA communicating with FastAPI over REST.
2. **FastAPI Backend (`api/` + `services/`):** Handles authentication/RBAC, input validation, snapshot creation, job enqueueing, polling, and copilot requests. Never runs heavy CP-SAT solves in-process.
3. **Isolated Optimization Worker (`worker/`):** Dedicated heavy compute process that atomically claims queued jobs, loads immutable snapshots, runs ShiftOpt + independent validation, and persists results in short transactions.
4. **Singleton Monitoring Process (`monitoring/`):** Dedicated scheduler process (not duplicated per FastAPI worker) running periodic environmental (~30 min) and regulatory (~15 min) checks, flagging affected plans stale.

```mermaid
flowchart TD
  UI[React + TypeScript SPA] -->|REST| API[FastAPI Modular Backend]
  API --> DATA[(SQLite: snapshots, jobs, plans, audit)]
  API --> SERVICES[Planning / RegulaGuard / Backlog / WageShield / Copilot]
  SERVICES --> EXT[Open-Meteo / Official Sources / Gemini]
  DATA <--> WORKER[Isolated CP-SAT Worker + Independent Validator]
  MON[Singleton Monitoring Process] --> SERVICES
  MON --> DATA
  WORKER --> DATA
```

---

## 3. Database Persistence Architecture

- **Engine:** SQLite on a local persistent Docker volume (PostgreSQL-compatible SQLAlchemy models + Alembic migrations).
- **Concurrency & Integrity:** Foreign keys enabled, short write transactions, appropriate busy timeout, and WAL mode evaluation on the target filesystem. External API calls must never hold open database transactions.
- **Immutability & Scoping:** Planning snapshots are canonicalized and SHA-256 hashed. Every record, snapshot, job, and cache lookup is scoped by `organization_id`.

---

## 4. Asynchronous Job Lifecycle

- Long-running optimizations return an immediate job acknowledgement (proposed HTTP `202`) rather than blocking API threads.
- **Job States:** `queued` $\rightarrow$ `running` $\rightarrow$ `completed` | `partial` | `failed` | `cancelled` (distinct from CP-SAT solver statuses `OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `UNKNOWN`, `MODEL_INVALID`).
- **Reliability Mechanisms:** Atomic job claiming, lease/heartbeat tracking, idempotency keys scoped to organization and operation, bounded retries, cancellation support, external watchdog, and stale-lease recovery. Only independently validated incumbents may be returned on `partial` completion.

---

## 5. Module Dependencies & Ownership

- `core/`: Shared contracts, enums, config.
- `data/`: Importer, repository, snapshot builder, synthetic generator.
- `environment/`: Open-Meteo client, 30-min resampling, scenario generator, dominance check.
- `regulations/`: RegulaGuard rule engine, verification, deterministic eligibility.
- `backlog/`: 7-day readiness, remaining work accounting, counterfactual interventions.
- `optimizer/`: Sparse CP-SAT variables, model builder, constraint modules (`workers`, `tasks`, `activities`, `exposure`, `finance`, `backlog`), greedy/deterministic/robust solvers, adaptive targets, Pareto filter.
- `finance/`: WageShield pay terms, calculator, disruption ledger.
- `validation/`: Independent input, schedule, and metric validators.
- `services/`, `copilot/`, `database/`, `api/`, `worker/`, `monitoring/`, `frontend/`.

---

## 6. Performance, Resource Management & Failure Recovery

- **Performance:** Sparse variable creation ($B_{i,j,t}=1$), precomputed coefficients, shared wall-clock budget across targets/stages with reserved validation time, solution hints, and canonical-hash result caching.
- **Failure Recovery & Graceful Degradation:** Watchdog enforces hard timeouts; solver `UNKNOWN` preserves prior validated incumbents; Gemini outages degrade gracefully to deterministic explanations and core scheduling; monitor outages surface explicit stale/unverified freshness indicators rather than false-current status.

---

## 7. Approved vs. Rejected Alternatives

- **Approved:** Modular backend + isolated worker + singleton monitor; FastAPI from day one; React/TypeScript/Vite; sparse time-indexed CP-SAT core; single Gemini copilot with tool allowlists.
- **Rejected:** Single Streamlit script; traditional monolith; full microservices (Kafka/RabbitMQ/Redis/Kubernetes); Redux/Next.js initially; LangGraph / autonomous multi-agent product; custom solver implementation.

---

## 8. Unresolved Details

- Exact authentication implementation (e.g., JWT/OAuth2 provider) pending backend foundation.
- Exact SQLite WAL behavior verification on the target Docker host filesystem.
- Specific package versions, lockfiles, and PyMuPDF/UI asset licensing review.
