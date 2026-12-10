# SmogShift

SmogShift is a pan-India, multi-industry, exposure-aware workforce scheduling platform. It plans shifts around air-quality scenarios, checks earnings preservation (WageShield), and keeps regulatory enforcement jurisdiction-specific. Delhi NCR construction data in this repository is a synthetic demonstration fixture only â€” it is not the platform's target market or exclusive geography, and no nationwide regulatory coverage is claimed where verified evidence is unavailable.

- **Authoritative specification:** [docs/SmogShift_Cumulative_Design_Record_V5.0.md](docs/SmogShift_Cumulative_Design_Record_V5.0.md)
- **Governance:** [AGENTS.md](AGENTS.md)
- **Release inventory / verification report:** [docs/B10_RELEASE_REPORT.md](docs/B10_RELEASE_REPORT.md)

## License status

Project source and documentation remain copyrighted by their respective contributors. All rights reserved; this repository grants no project license. Third-party components retain their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The public snapshot uses pypdf for PDF text extraction; scanned PDFs require human review.

## Technology stack

- Backend: Python, FastAPI, SQLAlchemy 2.0, Alembic (SQLite locally), OR-Tools CP-SAT solver, durable API jobs with a separate worker process.
- Copilot: server-only Gemini configuration with deterministic fallback when unconfigured or unavailable; simulation-only.
- Frontend: React 19, TypeScript, Vite. Locally bundled Manrope (interface) and Instrument Serif (editorial heroes) fonts under `frontend/public/fonts/` with OFL license notices. No CDN scripts.
- Auth: organization-issued opaque bearer tokens (supervisor / reviewer / approver roles). No password system.

## Local startup (Windows CMD)

Run each numbered step in its own CMD window. All commands are run from the repository root unless stated otherwise.

### 1. Database + synthetic demonstration (creates/migrates DB, seeds demo, prints tokens once)

```
set SMOGSHIFT_DATABASE_URL=sqlite:///./smogshift_demo.db
set PYTHONPATH=backend\src
backend\.venv\Scripts\python.exe -m smogshift.demo
```

The demo command runs Alembic migrations to head, seeds the synthetic construction fixture, provisions demo supervisor/reviewer/approver tokens, and prints them once. Copy the supervisor token for sign-in. Tokens expire after 24 hours by default; re-running on a fresh database re-provisions them. Never commit the database file or printed tokens.

Optional server-only Gemini key (leave unset for deterministic fallback):

```
set SMOGSHIFT_GEMINI_API_KEY=your-key-here
```

### 2. API

```
set SMOGSHIFT_DATABASE_URL=sqlite:///./smogshift_demo.db
set PYTHONPATH=backend\src
backend\.venv\Scripts\python.exe -m uvicorn smogshift.api.main:create_app --factory --port 8000
```

Health check: `curl http://127.0.0.1:8000/health`

### 3. Worker (separate window, same environment variables)

```
set SMOGSHIFT_DATABASE_URL=sqlite:///./smogshift_demo.db
set PYTHONPATH=backend\src
backend\.venv\Scripts\python.exe -m smogshift.worker.main
```

### 4. Frontend (separate window)

```
cd frontend
npm.cmd run dev
```

Open http://127.0.0.1:5173 â€” sign in with the supervisor token from step 1, then run: snapshot â†’ optimization run â†’ compare plans â†’ validate â†’ WageShield â†’ Copilot.

### Docker alternative

```
docker compose up --build
```

## Benchmark results (B09, actual solver outputs)

From `benchmarks/b09_tierb_result.json` (Tier B construction fixture, seed 42) and `benchmarks/b09_small_result.json`:

- Original schedule (B0): NOT_CONSTRUCTED â€” validation errors H01/H22, H06/H31, H13.
- Greedy (B1): Tier B TIMEOUT after 58.0s (feasibility unknown); small fixture NO_VALIDATED_CANDIDATE.
- Deterministic CP-SAT (B2): validated candidate; Tier B baseline and capped pay both 607500 paise (full capped-earnings preservation).
- Robust CP-SAT: validated candidate with worst-scenario exposure reported in the result JSON.

These are synthetic-fixture results, not production performance claims.

## Honest limitations

- Simulation-only: validated plans require human approval before any operational use; nothing is auto-approved.
- Regulatory coverage is jurisdiction-specific and shown only where verified evidence exists.
- Copilot falls back deterministically when Gemini is unconfigured/unavailable; it never performs approvals.
- Local SQLite is for demonstration; production deployment, secrets management, and token provisioning per organization are out of scope for this local setup.
- No password authentication system; access is via organization-issued tokens provisioned by an administrator.

## Verification (B10)

- Backend targeted suites (B06 security/API, B08 copilot/integration, health): 31 passed.
- Frontend unit test: 1 passed. Frontend production build (tsc + vite): passed.
- Live startup workflow verified: migrate + seed â†’ API health â†’ identity (401 unauthenticated, 200 authenticated) â†’ snapshot 201 â†’ run 202 â†’ worker completed â†’ 1 validated_simulation plan â†’ validate valid â†’ WageShield 200 â†’ Copilot deterministic_fallback, simulation_only=true.
