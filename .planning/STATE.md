# SmogShift Project State

- **Current milestone:** `B05` **CONDITIONALLY ACCEPTED** for simulation and clean-install development (`IMP-021`/`IMP-022` & `R01–R06` verified; operational release gates preserved). Ready for `B06` planning upon human authorization.
- **Authorized baseline:** `main` at `e9be4ed759a6408f0ecc1b26281cd632292ab5c5`.
- **Preserved Operational Release Gates:** Authenticated review (`B06`), regulatory supersession reconciliation, authoritative input consistency, and source freshness.
- **Authority:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md`, SHA-256 `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`. Sections 41, 44, 61–64 and D106 govern persistence and fixtures.
- **Decision provenance:** User approved B02-C completion and a new 0002 revision with financial preflight on 2026-12-08. The migration preserves 0001 and blocks populated pay-term, projection or disruption-ledger tables for explicit reconciliation.
- **Local verification:** 170 targeted tests passed across seven modules. Fresh and legacy migration cases, ORM metadata parity, SQLite foreign keys, snapshot integrity and the D106 two-worker case passed. One intermediate test fixture omitted a required home site and was corrected.
- **B02-C handoff:** See the acceptance trace in REQUIREMENTS.md and the external B02-C review ZIP for source, changes, commands, durations, outcomes and rollback guidance. Synthetic snapshot readiness covers validated supplied input. B03 owns ingestion and freshness integration.
- **Later gates:** B04 solver and independent output validation; B05 WageShield workflow; B06 authenticated API authorization; B08 Gemini integration; B09 benchmark execution.
- **Executor:** Codex, GPT-6 family. Workspace changes remain uncommitted.

## Historical evidence

The committed B02 review package reports 113 local passes, 108 independently reproduced in the planning record, and metadata agreement at 0001. Current B02-C results are recorded separately.

- **Wave 1–3 Evidence:** Python `3.14.3` deps locked (`ortools==9.15.6755`, `fastapi==0.165.2`, `pydantic==2.14.4`); `pytest` 6/6 passed (`test_health.py` 2/2, `test_contracts.py` 4/4); `vitest` 1/1 passed; `tsc -b && vite build` passed; `openapi-typescript` generated `api.d.ts`; `compose.yaml` 4-service build, live `/health` (200), frontend (200), worker/monitor logs, and clean shutdown verified.
- **Accepted GSD Limitations:** `W006` (no phase directories on disk prior to execution) and `W010` (no `gsd-*` agents in global `.gemini/antigravity/agents`; falls back to `general-purpose`).


## B03 integrity correction handoff (2026-12-09)

Baseline fe4df78e61e4ce01722a7ed903db699c2080ad1f with existing uncommitted B03 ingestion work. The correction preserves that starting work and records its own diff separately in the external review archive. Migration 0003 adds reviewed evidence and immutable source bindings without backfilling verification. Operational consumption validates persisted source coverage and invalidates changed regulatory versions. The independent read-only verifier classified all five requested corrections PASS within B03 scope. Authenticated reviewer identity remains the B06 gate. See external B03 correction evidence for exact commands, initial failures, repairs and final results.


## B04 Wave 1 handoff

Eight solver/test files implement typed policy contracts, sparse scheduling and occupational paths, integer accounting, bounded target discovery and staged solve interfaces. Solver output remains internal and pending independent validation. Later waves own validator, comparator and persistence integration. The approved policy/reserve decision and corrected fairness labels are in DECISIONS.md and OPTIMIZATION.md.

Targeted test evidence and the Wave 1 constraint trace are recorded externally in the chat's B04-wave1 evidence directory. The read-only verifier independently checked the original 25-test core and H30/H24 counterexamples. Its final pass was interrupted by a service usage limit. Final local tests cover corrected anchors, phase allocation ceilings, H33 and interrupted stages. Full final independent acceptance remains pending.

Wave 1 final local evidence: 43 affected tests passed (25 core and 18 hierarchy), each module under a 120-second process budget. No local failing checks. Final independent review and production-scale budget performance remain NOT VERIFIED. The full trace is B04-wave1/VERIFICATION.json in the external chat evidence directory.


## B04 Wave 2 handoff

User authorized one implementation agent and no Wave 3, ZIP or extra reports. Independent reconstruction, pollution-aware greedy construction, V01 diagnostics and validated Pareto filtering are implemented. Public interfaces are exported by solver/__init__.py. H33 inspection demonstrated that the Wave 1 scalar M record could not establish individual cold-start protection; Candidate now retains the M-stage reference slots without changing solver objectives or constraints. Old candidates without required reference evidence fail validation. Output remains simulation-only; no automatic recommendation policy is assumed.

Verification: `python -m pytest backend/tests/test_independent_validator.py backend/tests/test_solver_greedy_pareto.py -q --tb=short` passed 44 tests in 7.44s (12.47s process wall). After adding split-placement coverage, the affected greedy/Pareto module passed 19 tests; unchanged independent-validator evidence is reused (26 tests). Affected Wave 1 modules `test_solver_core.py test_solver_hierarchy.py` passed 43 tests in 5.64s (8.80s process wall). Every invocation had a 120s subprocess timeout. Intermediate failures identified test setup/expectation errors (invalid zero work limit, lock label, inconsistent hourly fields, and an actual S03 Pareto tradeoff); these were corrected without weakening feasibility assertions. No full suite or benchmark was run.

Limitations: greedy fixes crews per task and caps occupational alternatives at 32 per worker / 512 combinations, so failure is not proof of infeasibility. Validation reconstructs feasibility and checks stage consistency, not an independent optimality proof. Production-scale performance, independent phase acceptance and persistence integration remain unverified/later-wave work. No commits or pushes.


## B04 persistence repair acceptance (2026-12-09)

Baseline and V5.0 authority/hash remain as recorded above. One implementation agent; no additional reviewer after resume. Migration 0004 and repaired persistence preserved on resume. Changed scope: database/models.py, migrations/versions/0004_solver_evidence.py, solver/persistence.py, tests/test_b04_integration.py, DECISIONS.md and this handoff. Earlier working-tree changes are preserved. No mathematical module changes for this repair.

| Invariant | Executable evidence in test_b04_integration.py | Result |
| --- | --- | --- |
| H23/D106 owed/actual/capped values; above-baseline earnings; deterministic vs all-scenario metrics | test_exact_financial_scenario_and_stage_values (both modes) | PASS: owed/actual/cap 300/300/200; exact base/worst/max 10800/48000/24000 |
| Distinct adaptive targets and no cross-target dominance | test_distinct_targets_not_cross_filtered | PASS: exactly two distinct targets under one run |
| Exact scenario identity, coefficients, units, provenance, scope, refreshed consumption | test_exact_source_linkage_rejects_damage (10 cases); test_cached_source_cannot_hide_external_change; test_immutable_binding_and_stale_coefficient_consumption | PASS |
| Complete stage evidence, SKIPPED/UNKNOWN, fractional bounds, reproducible request and real timing | test_interrupted_stage_retains_candidate_and_fractional_bound; test_real_solve_execution_evidence_and_timing; test_false_status_evidence_rejected_before_writes (4); test_false_execution_duration_rejected | PASS |
| Atomic writes and caller-owned rollback | test_real_mid_write_failure_rolls_back_without_caller_rollback; test_second_adaptive_alternative_failure_rolls_back_entire_run | PASS: all eight run/child tables empty after injected failure, without caller repair |
| Migration preservation and ORM parity | Fresh head migration in integration fixtures; test_0004_preserves_populated_0003_and_metadata | PASS: old wages/stages preserved, new metadata NULL, no invented bindings, empty metadata diff and foreign_key_check |
| Tampered candidate cannot bypass consumption validation | test_tamper_rejected_even_with_validated_wrapper | PASS |

Observed commands used backend/.venv/Scripts/python.exe -m pytest and -q --tb=short: initial test_b04_integration.py run: 18 passed in 20.63s (25.44s process wall, 120s timeout); outstanding -k 'false_status or false_execution or cached_source or 0004': 7 passed/18 deselected in 11.02s (17.12s wall, 120s timeout); final ::test_second_adaptive_alternative_failure_rolls_back_entire_run: 1 passed in 9.60s (15.71s wall, 30s timeout). These are 26 distinct passing cases with valid unchanged evidence reused, not a claim of one 26-case rerun. No test failures or timeouts in these runs. Existing Alembic path_separator deprecation warning only. git diff --check passed; git diff --exit-code confirms 0001–0003 unchanged.

Prior read-only review reproduced fabricated skipped-stage evidence and contradictory elapsed-time counterexamples; persistence now rejects them, covered above. Its source review classified financial/source/target/transaction fixes PASS; final runtime assertions are local evidence, not independently rerun. NOT VERIFIED: production-scale timing, full-system release acceptance and operational authorization. Simulation-only boundaries remain enforced. Caller must commit the transaction explicitly. Candidate-only timing is unknown; legacy runs without bindings cannot pass bound-request consumption. No ZIP, full suite, B05, commits or pushes.

- **B05 Wave 1 Note:** Non-hourly financial support (`daily`/`salaried`/`piece`/`unknown`) remains explicitly outstanding; `wageshield.py` blocks non-hourly projections pending approved formulas.


## B05 IMP-019–021 mathematical handoff

User approved completion of the accidental partial IMP-021 implementation, with one implementation agent, no reviewers/package/B06/commits/pushes. Existing typed prefix/pay fields and helper tests were retained and strengthened; helper-only checks are now backed by CP-SAT and independent consumption validation. Migration 0005 was not edited (SHA-256 359F9027CC6DA3C0EEC46555C351ADFA6C162CEAF51DD06E92F09630CADA4B53). Stable entry points: SolveRequest.with_execution_prefix, solve/solve_target, validate_candidate, and prepare_future_only_reoptimization (prefix mandatory).

Changed scope: solver/contracts.py, execution.py (new contract checks), scheduling.py, accounting.py, preflight.py, cpsat_model.py, validator.py and exports; services/monitoring.py future-only entry; test_b05_mathematics.py, test_execution_prefix_imp021.py and the actual prefix-consumption assertion in test_b05_integration.py. Other uncommitted B05 work was preserved. Revert these mathematical/adapter changes together to roll back; do not modify 0005 or unrelated working-tree files.

Acceptance trace (test_b05_mathematics.py unless stated):
- PASS: immutable history + realized exposure/pay + partial completion: test_partial_completion_realized_exposure_pay_and_changed_past_rules; immutable historical non-task states, travel-end boundary and future restrictions have separate positive/negative cases.
- PASS: remaining demand and completion credit: test_completed_task_never_scheduled_again_and_future_ban_preserves_past; test_changed_future_ban_does_not_erase_or_complete_partial_work (essential infeasible vs deferred incomplete).
- PASS: continuity: test_continuous_work_and_incomplete_rest_cross_cutoff, test_completed_historical_rest_not_reopened_by_new_minimum, end-of-horizon and departed-worker boundary cases.
- PASS: entitlement, D106 and guarantee/allowance non-duplication: test_non_hourly_consumption (daily/salaried/piece), test_daily_partial_entitlement_and_previous_guarantee_not_duplicated, test_applied_guarantee_survives_lower_future_floor; test_piece_actuals_and_projections_are_separate asserts actual vs future output-derived earnings exactly.
- PASS: missing/conflicting terms, prefix/date/hash/demand/work tampering, huge cutoff and missing historical classifications reject; candidate historical-state tampering rejects at independent consumption.
- PASS: monitoring requires prefix and returns only independently validated bound candidates; test_b05_integration.py now exercises actual companion-prefix consumption instead of treating an entire proposed schedule as execution history.

Observed targeted commands used backend/.venv/Scripts/python.exe -m pytest with -q --tb=short. Last math/helper/B05 integration run: 34 passed in 9.16s (12.03s process wall, 120s bound). Two subsequently added retrospective-rule counterexamples initially failed; after correction, the selected six affected cases passed in 6.21s (9.08s wall, 60s bound), yielding 36 distinct B05 extension/helper/integration cases. Reused affected B04 evidence: core 25 + independent validator 26 passed in the earlier combined run; hierarchy 18 + greedy/Pareto 19 passed in the later 61-pass affected run (8.57s pytest, 13.69s wall, 120s bound). These are 124 distinct passing affected cases across runs, not a claimed single full-suite execution. Early syntax/collection and horizon-representation failures were corrected; subsequent targeted checks passed. Existing Alembic path_separator deprecation warning only. git diff --check passed.

Limitations / NOT VERIFIED: production-scale timing, authenticated execution-evidence provenance (B06), and automatic reconstruction of the full companion contract from 0005 rows. Prefix evidence must explicitly reconcile task-slot progress and boundary classifications. Supported piece projections are linear verified per-worker/task-slot output rules; no invented productivity or arbitrary wage formulas. Greedy has no dedicated future-prefix constructor and may report no validated candidate; the approved extension is integrated into CP-SAT and independent validation. No full-suite/research benchmark or independent reviewer was run for this task.


## B05 Partial Acceptance & Rule 7 Stop (2026-12-09)

Three bounded B05 application-integration repair cycles are exhausted; affected implementation is **STOPPED under AGENTS.md Rule 7** pending human approval.

### Confirmed / Accepted
- **Mathematical Core:** All Codex `IMP-019–021` solver modules (`backend/src/smogshift/solver/*.py`) preserved unchanged versus previous B05 archive (`124` mathematical tests passed).
- **Schema & Migrations:** Both fresh (`head`) and existing (`0004 -> head`) migration `0005` upgrade paths pass; `alembic.autogenerate.compare_metadata() == []`; migrations `0001–0004` unchanged; `V5.0` SHA-256 (`9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`) unchanged.
- **Targeted B05 Suite:** `49 passed, 13 warnings in 13.42s` (`test_wageshield_ledger.py`, `test_backlog_interventions.py`, `test_monitoring_reoptimization.py`, `test_b05_integration.py`, `test_execution_prefix_imp021.py`, `test_b05_mathematics.py`).

### Outstanding Blockers (Operational Gate Retained)
1. `monitor/main.py` default `main()` handler is a no-op (`lambda _job: None`) that marks `MonitoringJob` rows `completed` without executing reoptimization.
2. Scheduled source retrieval (Open-Meteo / CAQM polling) is absent from the monitoring daemon loop.
3. `task_executions` and `worker_slot_executions` lack composite organization-scoped foreign keys (`(organization_id, task_id)`, `(organization_id, worker_id)`).
4. Incomplete historical financial provenance in `worker_slot_executions` (single `earned_pay_paise` column cannot decompose productive earnings vs applied guarantees/allowances without the companion contract).
5. `evaluate_counterfactual_intervention` (`services/interventions.py`) makes DB `session` evidence verification optional (`session: Session | None = None`).
6. `services/backlog.py` 7-day scope/conservation enforcement is optional (`horizon_start_date: date | None = None`).
7. `follow_up_events` returned by `complete_durable_monitoring_job` / `process_queued_monitoring_jobs` are not automatically resubmitted as new durable `MonitoringJob`s.
8. **T04 Remaining Outstanding:** Multi-worker concurrency locking, lease-expiry recovery for active `MonitoringJob`s, and event-source binding (tying promoted/coalesced `event_id`s to persisted source records) remain outstanding.

### Proposed Safe Isolation & Independent B06 Path
- Keep all B05 operational monitoring/auto-reoptimization paths gated behind `simulation_only` / operational release gates (not exposed as live operational automation).
- Proceed with **B06 simulation-mode API & UI development** using the accepted B04/IMP-021 mathematical core, validated snapshots, and read-only persistence, deferring live monitoring daemon activation until B05 blockers 1–7 are resolved under an approved follow-up task.


## B05 Conditional Acceptance & Closure (2026-12-10)

- **Status:** Conditionally accepted for **simulation and clean-install development**; operational release gates remain enforced (`B06` authenticated RBAC, human operational approval, regulatory supersession reconciliation, authoritative input consistency, source freshness). Unrestricted production readiness is **not** claimed.
- **Decisions & Resolutions:** `IMP-021`, `IMP-022`, and independent review corrections `R01–R06` (`PASS`).
- **Actual Test Evidence:**
  - `test_b05_imp022.py`: `23 passed, 25 warnings in 37.43s` (`R01–R06` regressions, nullable `model_run_at` + reviewed forecast promotion, `test_0006_populated_upgrade_preserves_rows_and_full_parity` with `compare_metadata() == []`).
  - Existing B05 suite (`test_wageshield_ledger.py`, `test_backlog_interventions.py`, `test_monitoring_reoptimization.py`, `test_b05_integration.py`, `test_execution_prefix_imp021.py`, `test_b05_mathematics.py`): `70 passed, 33 warnings in 101.84s`.
  - Historical B02/B04 regression compatibility (`test_b02_final_corrections.py`, `test_b02_completion.py`, `test_b04_integration.py`): `179 passed, 41 warnings in 55.32s` (test-only compatibility updates; production code, solver, migrations `0001–0006`, and `V5.0` preserved).
  - Remaining B01–B04 modules (`test_health.py`, `test_contracts.py`, `test_db_models.py`, `test_imports_snapshots.py`, `test_synthetic_fixtures.py`, `test_b02_integration.py`, `test_forecasts_scenarios.py`, `test_regulatory_eligibility.py`, `test_b03_integration.py`, `test_b03_consumption.py`, `test_solver_core.py`, `test_solver_hierarchy.py`, `test_independent_validator.py`, `test_solver_greedy_pareto.py`) passed prior to the three test-only compatibility edits.
- **Residual Limitation:** Legacy pre-`0006` unbound `monitoring_jobs` (`source_event_id IS NULL`) are safely isolated (`legacy_unbound_isolated`) and valid source-bound follow-ups are promoted, while legacy rows lacking a `MonitoringSource` cannot invent event-source bindings.
