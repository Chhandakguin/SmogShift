# B10 Release Preparation — File Inventory & Verification Report

Date: 2026-12-10. Scope: release preparation only. No commits, pushes, publication, migrations, solver changes, or Codex were performed.

## Startup (Windows CMD, one window per step)

1. Database + synthetic demo: `set SMOGSHIFT_DATABASE_URL=sqlite:///D:/Coding/SmogShift/smogshift_demo.db` then `set PYTHONPATH=D:\Coding\SmogShift\backend\src` then `backend\.venv\Scripts\python.exe -m smogshift.demo` (migrates to head, seeds synthetic fixture, prints supervisor/reviewer/approver tokens once).
2. API: same environment, `backend\.venv\Scripts\python.exe -m uvicorn smogshift.api.main:create_app --factory --port 8000`
3. Worker: same environment, `backend\.venv\Scripts\python.exe -m smogshift.worker.main`
4. Frontend: `cd frontend` then `npm.cmd run dev` (http://127.0.0.1:5173)

Full instructions: [README.md](../README.md).

## Verified live workflow (actual outputs)

- Alembic upgrade to head: OK. Demo seed: organization `delhi_ncr_construction_org`, synthetic=true.
- API health: `{"status": "ok", "service": "smogshift-api"}`.
- Identity: unauthenticated 401; authenticated 200 with actor `demo-supervisor`, organization `delhi_ncr_construction_org`, roles `[supervisor]`.
- Snapshot creation: 201, validation_status=validated, simulation_only=true.
- Optimization run: 202 queued → worker completed; 1 plan, validation_status=validated_simulation.
- Validation (reviewer): 200, valid=true, violations=[].
- WageShield: 200 with per-worker projections (expected/owed/retained/capped-baseline-preserved paise).
- Copilot (no Gemini key configured): 200, status=fallback_deterministic, mode=deterministic_fallback, simulation_only=true, approval_performed=false.

## Test evidence

- Backend targeted suites (test_b06_security, test_b06_api, test_b08_copilot, test_b08_integration, test_health): 31 passed.
- Frontend: vitest 1 passed; `npm.cmd run build` (tsc + vite) passed.

## Fonts

Bundled locally from `SmogShift_Fonts/` (OFL-licensed) into `frontend/public/fonts/manrope/` (Regular/Medium/SemiBold/Bold/ExtraBold + LICENSE-OFL.txt) and `frontend/public/fonts/instrument-serif/` (Regular/Italic + LICENSE-OFL.txt). Wired via `@font-face` in `frontend/src/styles.css`. No CDN.

## Secrets / hygiene scan

- `git grep` over tracked files for common secret patterns (Google API keys, sk- tokens, private-key headers, hard-coded password/api_key assignments): no matches.
- Tracked files matching sensitive-name patterns: `.env.example` (empty placeholder values only) and `SmogShift_B02_Final_Review.zip` (pre-existing tracked review archive — flagged for human decision; not removed without approval).
- Untracked local artifacts present in the working tree (not committed): demo/test SQLite databases under `.pytest_tmp*` and `backend/smogshift.db`, review ZIPs `SmogShift_B06_Review.zip`. These must not be committed; `.b10_demo.db` verification database was deleted after use.

## Release file inventory (release-relevant paths)

- Backend: `backend/src/smogshift/` (api, copilot, core, database, fixtures, monitor, services, solver, worker, demo.py), `backend/migrations/versions/0001–0007`, `backend/openapi.json`, `backend/tests/`, `backend/pyproject.toml`, `backend/requirements.txt`, `backend/Dockerfile`, `backend/alembic.ini`.
- Frontend: `frontend/src/` (App.tsx, pages.tsx, api.ts, styles.css, main.tsx), `frontend/public/fonts/`, `frontend/package.json`, `frontend/vite.config.ts`, `frontend/Dockerfile`, `frontend/index.html`.
- Benchmarks: `benchmarks/b09_construction.py`, `benchmarks/b09_stress_tests.py`, result JSONs.
- Docs: `docs/` (V5.0 specification, API, BENCHMARKS, DESIGN_SYSTEM, this report), `README.md`, `AGENTS.md`, `compose.yaml`, `.env.example`.

## Limitations

Simulation-only; human approval required before operational use. Jurisdiction-specific regulatory enforcement only where verified. Deterministic Copilot fallback without a server-side Gemini key. Local SQLite demonstration setup; no password auth system. Browser-workflow verification was via live API/worker processes plus frontend build/unit tests, not an interactive browser session.
