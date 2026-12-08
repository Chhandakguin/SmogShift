# B02 final correction review

Status: ready for human B02 review, uncommitted. B03 was not started.

## Scope and provenance

Authorized by the user's seven confirmed independent-review defects. The starting tree already contained uncommitted B02 work; this cycle preserves unrelated changes. The correction diff compares against those starting working files, not merely HEAD. `git_tracked_diff.txt` also records existing changes and must not be mistaken for this cycle's scope.

Master: V5.0, SHA-256 `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`. References: V5.0 Sections 41, 53, 61, 64; DATABASE.md, BENCHMARKS.md Section 4, OPTIMIZATION.md, H23, D106. Starting/current HEAD: `4ee944c10025857614ebb6f850c728069a0aed71`. Executor: Codex (GPT-6 family; exact runtime model identifier unavailable).

## Corrections and decisions

1. **Fixtures:** exact six approved names and IND001–IND006 IDs; benchmark worker/task sizes 20/15, 12/10, 10/12, 15/12, 8/8, 15/15; 18 half-hour slots. `small=True` retains separate 4-worker/3-task test data. These are synthetic data fixtures, not evidence of six-sector solver support or complete Tier A enumeration coverage.
2. **H23:** WageProjection rejects projected pay below owed pay. Negative test added; existing D106 property test retained.
3. **Isolation:** organization_id on tenant-owned children, composite unique parent keys and 33 organization-aware foreign keys. A fixed acceptance matrix verifies both INSERT and UPDATE rejection for every reference (66 cases), including Worker.home_site_id. Global industry/forecast/scenario/regulatory catalog metadata retains the existing shared schema. This is relational write isolation, not a claim that future API authorization is implemented.
4. **Imports:** confirmation defaults to false and must be exactly true. Caller supplies the reviewed mapping and token bound to the exact ordered source columns and mapping. Changed/ambiguous mappings fail. Numeric parsing rejects booleans, fractions, missing/non-finite/malformed values and signed-64-bit overflow. The token is a review-binding checksum, not an authentication credential.
5. **Snapshots:** partial JSON is explicitly stored as an immutable **draft**. The database blocks an unsupported validated label, and `require_optimization_ready` rejects drafts. B02 has no complete domain-input validator; this correction deliberately does not manufacture one or advance to B03. Producing validated optimization-ready inputs remains a future acceptance gate. Hashing alone is not input validation.
6. **Targets/results:** CandidatePlan stores the complete D106 `(target_b_paise, target_u_slots, target_t_score)` tuple without invented defaults. SolverStageResult retains stage_index, solver_status, proven_bound and elapsed_ms, and adds the objective_value required by V5.0 Section 41. Checks reject negative targets/timing/index and unsupported solver statuses. Persistence round-trip tested.
7. **Migration:** initial unaccepted revision 0001 is frozen explicit DDL, reconciled with ORM columns, constraints and indexes. Fresh upgrade plus `compare_metadata(...) == []` and empty `PRAGMA foreign_key_check` passed. Snapshot UPDATE/DELETE triggers retained. No live or existing user database was altered. This revision is for fresh databases; an existing database already stamped 0001 needs a separately approved upgrade/data-migration strategy, not another `upgrade head`.

## Verification

113 affected tests passed in the final/reused valid evidence. Each module ran separately under an enforced 120-second subprocess timeout. No full backend/frontend suite, container build, benchmark, dependency reinstall or unrelated test run was performed. Commands were executed from `backend`: `.venv/Scripts/python.exe -m pytest tests/<module> -q --tb=short`.

| Module | Final result | Wall-clock seconds |
|---|---|---:|
| test_contracts.py | 5 passed in 1.89s | 4.894 |
| test_synthetic_fixtures.py | 3 passed in 1.44s | 4.205 |
| test_imports_snapshots.py | 3 passed in 10.21s | 16.921 |
| test_db_models.py | 3 passed, 1 warning in 7.99s | 14.478 |
| test_b02_integration.py | 2 passed, 2 warnings in 12.35s | 19.018 |
| test_b02_final_corrections.py | 97 passed, 1 warning in 14.65s | 20.2 |

Initial final-corrections run: 96 passed, 1 failed because a duplicate plan/stage unique key masked the expected FK error. One test-data repair assigned a distinct stage index; the rerun passed all 97. Both logs are preserved. No product assertions were weakened. Earlier passing contracts, migration and integration evidence was reused where inputs were unchanged. No timeouts or skipped tests.

`git diff --check` and `git apply --reverse --check evidence/correction.diff` passed (30-second budgets). Ruff is not installed in the existing venv, so lint verification is unavailable; no packages were installed. Alembic emits an existing path_separator deprecation warning. PostgreSQL and downgrade execution were not tested.

## Changed files

- `backend/src/smogshift/core/contracts.py`
- `backend/src/smogshift/database/models.py`
- `backend/src/smogshift/fixtures/synthetic.py`
- `backend/src/smogshift/services/imports.py`
- `backend/src/smogshift/services/snapshots.py`
- `backend/tests/test_b02_final_corrections.py`
- `backend/tests/test_b02_integration.py`
- `backend/tests/test_contracts.py`
- `backend/tests/test_db_models.py`
- `backend/tests/test_imports_snapshots.py`
- `backend/tests/test_synthetic_fixtures.py`
- `backend/migrations/versions/0001_initial_schema.py`
- `.planning/STATE.md`

## Review and rollback

The package contains backend source, affected tests, migration/config/dependency references, the approved specifications used, GSD handoff, raw verification evidence, correction diff and SHA-256 manifest. No credentials, databases, caches or virtual environments are included.

The source/schema rationale and diffs were reviewed; fresh metadata equality provides the structural migration check. For source rollback on this exact unchanged final tree, first run `git apply --reverse --check <package>/evidence/correction.diff`, then apply it in reverse only if rollback is authorized. This restores the user's pre-correction uncommitted B02 files and removes the new regression test. The check passed during this cycle; rollback was not executed. It is not a database rollback procedure.

Remaining gates: human B02 acceptance; complete optimization-input validation before any readiness claim; Ruff lint when an approved environment provides it. No commit, branch, merge, push or deployment performed.
