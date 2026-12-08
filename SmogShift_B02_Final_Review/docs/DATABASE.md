# SmogShift Database & Data Engineering Specification (V1.0)

- **Document:** `docs/DATABASE.md` (V1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md`
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Phase 2 (Sections 17–22), Phase 3 (Section 38), Phase 4 (Section 43), Phase 5 (Section 61)
- **Relevant Decision/Constraint Identifiers:** D41–D46, H01–H36 (data/eligibility), V01–V08

---

## 1. Storage Architecture & Migration Strategy

### Approved Requirements
- **Round 1 Storage Engine:** SQLite (`DATABASE_URL=sqlite:///./smogshift.db`) is approved for Round 1 to minimize infrastructure risk under submission deadlines while maintaining full relational integrity.
- **Migration Target:** PostgreSQL is the designated future migration target (not a required tested deployment for Round 1).
- **ORM & Migrations:** Use SQLAlchemy models and Alembic migrations. Avoid unnecessary dialect-specific types and queries to preserve PostgreSQL compatibility.
- **Connection & Transaction Rules:**
  - Enable SQLite foreign keys on all connections.
  - Manage transactions explicitly.
  - Keep credentials and secrets out of Git.
  - Test migrations and data integrity.
- **Normalization vs. JSON:**
  - Prefer normalized relational tables for independent verification, lifecycle tracking, referential integrity, and querying (workers, qualifications, tasks, dependencies, rules, activations, plans, pay terms, disruption ledger).
  - Use validated JSON for versioned industry configurations, immutable snapshots, explanation metadata, or arrays where appropriate.
  - Forecast values and scenarios may use relational metadata paired with structured numerical arrays; benchmark records may use relational tables or structured files.

### Unresolved Physical Schema Decisions
- Exact physical DDL is not frozen; 24 or 30+ physical tables are acceptable as needed.
- Precise physical schema for actual execution records, approval identity, policy versions, and regulatory snapshot collections remains to be specified.

---

## 2. Logical Entity Relationship Model (30 Core Entities)

The central entity is `optimization_runs`, which references immutable versions of inputs and output plans.

### Module A — Organization & Industry Configuration (4 Entities)
1. **`industry_profiles`**: `industry_id` (PK), `industry_name`, `task_taxonomy` (JSON), `required_hazards` (JSON), `policy_version`, `enabled`.
   - *Responsibility:* Holds industry-specific terminology and hazard taxonomies outside core scheduling code.
2. **`organizations`**: `organization_id` (PK), `organization_name`, `industry_id` (FK), `timezone` (IANA), `currency`, `policy_id`, `created_at`.
   - *Responsibility:* Organization boundary and default localization/policy settings.
3. **`worksites`**: `site_id` (PK), `organization_id` (FK), `site_name`, `latitude`, `longitude`, `jurisdiction_id`, `timezone`, `operational_status` (`active`/`suspended`/`closed`), `regulatory_category`.
   - *Responsibility:* Geographic and jurisdiction boundary for environmental forecasts and regulatory applicability.
4. **`work_zones`**: `zone_id` (PK), `site_id` (FK), `zone_name`, `environment_type` (`outdoor`/`indoor`/`sheltered`/`mobile`), `capacity`, `local_pollution_source` (`true`/`false`/`unknown`), `concentration_data_source`, `protective_control_status` (`verified`/`unverified`/`unavailable`), `operational_status`.
   - *Responsibility:* Sub-site exposure and capacity zones. Indoor/sheltered zones are not automatically assumed cleaner.

### Module B — Worker Information (5 Entities)
5. **`workers`**: `worker_id` (pseudonymous PK), `organization_id` (FK), optional `display_name`, `employment_type` (`daily`/`hourly`/`salaried`/`other`), `active`, `maximum_work_minutes`, `duty_policy_id`, `home_site_id` (FK), `record_source` (`manual`/`imported`/`synthetic`).
6. **`worker_skills`**: `worker_id` (FK), `skill_code`, `verification_status`, verification reference/validity. Qualification-sensitive assignments require verified status.
7. **`worker_availability`**: `worker_id` (FK), `available_from`, `available_until`, `availability_status`, `source`.
8. **`worker_duty_restrictions`**: `restriction_id` (PK), `worker_id` (FK), `restriction_type`, `prohibited_zone_types`, `valid_from`, `valid_until`, `verification_status`, `authorization_reference`.
   - *Privacy Boundary:* Stores operational restrictions only, never medical diagnoses, Aadhaar, bank details, or complete medical files.
9. **`worker_exposure_history`**: `worker_id` (FK), `exposure_date`, `exposure_proxy`, `unit` (µg·h/m³), `coverage_minutes`, `source_type` (`measured`/`modelled`/`synthetic`), `methodology_version`, `assignment_id` (actual work if available), `completeness_status`.
   - *Null Semantics:* `null` means unknown and must never be presumed zero; `0` means explicit zero within the defined scope.

### Module C — Tasks & Operations (4 Entities)
10. **`tasks`**: `task_id` (PK), `site_id` (FK), `zone_id` (FK), `task_name`, `task_category`, `duration_minutes`, `required_workers`, `priority`, `earliest_start`, `latest_finish`, `splittable`, `min_segment_minutes`, `alternative_paid_work`, `status` (`pending`/`completed`/`deferred`), `hazard_tags` (JSON).
11. **`task_skill_requirements`**: `task_id` (FK), required skill, required count, individual vs. team qualification scope.
12. **`task_dependencies`**: `predecessor_task_id` (FK), `successor_task_id` (FK), `dependency_type` (finish-to-start initially), `minimum_lag_minutes`. Circular dependencies must be rejected.
13. **`baseline_assignments`**: `baseline_id` (schedule version), `worker_id` (FK), `task_id` (FK), `start_at`, `end_at`, `assignment_status` (`planned`/`locked`/`completed`), unique assignment reference for ledger linking.

### Module D — Environmental Intelligence (2 Entities)
14. **`forecast_snapshots`**: `forecast_id` (PK), `provider`, `model_name`, requested lat/lon, returned model lat/lon (if available), `fetched_at`, `model_run_at`, `native_resolution_km`, `native_interval_minutes`, `response_interval_minutes`, `raw_payload_hash`, `source_url`.
15. **`environment_readings`**: `reading_id` (PK), nullable `forecast_id` (FK), `site_id` (FK), optional `zone_id` (FK), `valid_from`, `valid_until`, `pollutant` (primary: PM2.5), nullable `concentration`, `unit` (µg/m³), `source_type` (`forecast`/`measured`/`assumed`), `quality_status` (`valid`/`stale`/`missing`/`invalid`), `coverage_scope` (`regional`/`site`/`zone`), `provenance_reference`.
   - *Resampling Rule:* Repeated hourly values (piecewise-constant) is the approved baseline for 30-minute slots; preserve transform version and source interval.

### Module E — Robust Scenarios (3 Entities)
16. **`scenario_sets`**: `scenario_set_id` (PK), `base_forecast_id` (FK), `generator_version`, `generated_at`, `calibration_status` (`illustrative`/`empirical`), `scenario_parameters`.
17. **`pollution_scenarios`**: `scenario_id` (PK), `scenario_set_id` (FK), `scenario_name`, `scenario_type`, `shift_minutes` or transformation parameters, nullable `probability`, `is_base`.
18. **`scenario_concentrations`**: `scenario_id` (FK), `zone_id` (FK), time slot, `pollutant`, `concentration`, `unit`, provenance/assumption reference (structured array acceptable).

### Module F — Regulatory Intelligence (4 Entities)
19. **`regulatory_documents`**: `document_id` (PK), `authority`, `document_title`, `document_number`, `issued_at`, `effective_from`, `effective_until`, `jurisdiction_id`, `official_url`, `document_hash`, `retrieved_at`, `verification_status`.
20. **`regulatory_rules`**: `rule_id` (PK), `document_id` (FK), `industry_id` (FK), `task_category`, `effect` (`prohibit`/`conditionally_allow`/`review`), `activation_condition`, `applicable_zone_types`, `exception_conditions`, `effective_from`, `effective_until`, `citation_location`, `rule_version`.
21. **`regulatory_activations`**: `activation_id` (PK), `document_id` (FK), `jurisdiction_id`, rule/stage reference, `action` (`activate`/`revoke`/`extend`), `effective_from`, `effective_until`, `verified_at`, `status`.
22. **`task_eligibility_decisions`**: `decision_id` (PK), task/time interval, regulatory snapshot reference, `status` (`eligible`/`prohibited`/`review`), `reason`, source/rule references.

### Module G — WageShield (3 Entities)
23. **`worker_pay_terms`**: `pay_terms_id` (PK), `worker_id` (FK), `pay_type`, `rate_paise` (integer), `normal_paid_minutes`, `guaranteed_pay_paise` (integer), `paid_break_policy`, `partial_day_policy`, `effective_from`, `effective_until`, `verification_status`.
   - *Monetary Unit:* All money stored in integer paise (e.g., ₹600 = `60000` paise). Daily wages and hourly rates are not interchangeable.
24. **`wage_projections`**: `plan_id` (FK), `worker_id` (FK), `expected_pay_paise`, `owed_pay_paise`, `projected_retained_pay_paise`, `potential_income_gap_paise`, `calculation_version`, `assumptions`.
25. **`disruption_ledger`**: `event_id` (PK), `worker_id` (FK), `task_id` (FK), `original_assignment_id`, `disruption_start`, `disruption_end`, `reason_code`, `regulatory_reference`, `alternative_assignment_id`, `actual_lost_work_minutes`, `estimated_income_gap_paise`, `event_status` (`projected`/`confirmed`/`resolved`).

### Module H — Optimization Runs & Outputs (5 Entities)
26. **`optimization_runs`**: `run_id` (PK), `organization_id` (FK), `planning_start`, `planning_end`, `slot_minutes`, `mode` (`deterministic`/`robust`), `forecast_snapshot_id`, `scenario_set_id`, `regulatory_snapshot_id`, `policy_version`, `input_snapshot_hash`, `solver_version`, `random_seed`, `time_limit_seconds`, `run_status`, `started_at`, `finished_at`.
27. **`candidate_plans`**: `plan_id` (PK), `run_id` (FK), `wage_target_paise`, `task_coverage_target`, `total_exposure_base`, `total_exposure_worst`, `maximum_worker_exposure`, `projected_retained_pay`, `priority_weighted_completion`, `schedule_change_count`, `solver_status`, `objective_bound`, `pareto_status`, `recommendation_status`, `validation_status`.
28. **`plan_assignments`**: `assignment_id` (PK), `plan_id` (FK), `worker_id` (FK), `task_id` (nullable FK for rest/non-task), `zone_id` (FK), `start_at`, `end_at`, `paid_minutes`, `assignment_type` (`work`/`rest`/`approved_other`).
29. **`plan_scenario_metrics`**: `plan_id` (FK), `scenario_id` (FK), exposure metrics, worker-level scenario exposure, evaluation metadata.
30. **`plan_approvals`**: `approval_id` (PK), `plan_id` (FK), `reviewer_id`, `approval_status`, `reviewed_at`, `reason`, `policy_version`.

---

## 3. Authorized Phase 3 Schema Extensions
- **Activity & Occupancy:** Record activity states (work, rest, waiting, supported travel) and zone occupancy for every slot.
- **Resources & Roles:** Support shared equipment/resources, role requirements, configurable fixed crews, and segment settings.
- **Travel & Pay:** Verified travel matrix between zones/sites; pay component semantics; candidate target tuple.
- **Backlog & Execution:** Backlog readiness, remaining demand, source, and actual execution records (kept strictly separate from generated candidate plans).

---

## 4. Immutable Snapshots, Provenance & Synthetic Data
- **Snapshot Architecture:** The solver consumes one complete, validated, versioned JSON-compatible input snapshot built via bulk database reads in a consistent transaction.
- **Canonical Hashing:** Canonicalize timestamp format (UTC + explicit IANA timezone), stable record ordering, integer/decimal units, policy/schema versions, and source versions before computing SHA-256 (`allow_nan=False`).
- **Immutability:** Any updated forecast, worker record, task, or rule creates a new snapshot; previous snapshots and runs are never overwritten.
- **Synthetic Data Requirements:**
  - Six labelled synthetic industry fixtures (`IND001` Construction, `IND002` Agriculture, `IND003` Delivery, `IND004` Municipal services, `IND005` Security, `IND006` Industrial operations).
  - Pseudonymous records only in public/demo datasets.
  - Synthetic exposure history must be confined to synthetic tests and explicitly labelled.


---

## 4. Phase 3–5 Schema Reconciliation & Extensions

To align the Round 1 SQLite logical schema with Phase 3–5 requirements (`H31`, `D106`, `F03`, and multi-stage lexicographic optimization):

- **Activity-State Representation (`H31`):** `schedule_assignments` (or a normalized `worker_slot_states` extension) must record the mutually exclusive slot state `activity_state` $\in \{\text{on\_task}, \text{idle\_paid}, \text{travel}, \text{break}, \text{off\_duty}\}$ and `location_zone_id` for every worker and 30-minute slot.
- **Capped Baseline Earnings (`D106`, `H23`, `H34`, `F03`):** `wage_projections` must store `baseline_pay_paise` ($P_i$), `projected_pay_paise` ($A_i$), `capped_baseline_preserved_paise` ($B_i = \min(A_i, P_i)$), `income_loss_paise` ($L_i = \max(0, P_i - A_i)$), `owed_pay_paise`, and `loss_ratio_bps` (for $P_i > 0$), plus plan-level `bpr_pct` and `wpr_pct`.
- **Candidate Targets & Per-Stage Solver Results:** `candidate_plans` (and a `solver_stage_results` child entity) must record the adaptive target tuple `(target_b_paise, target_u_slots, target_t_score)` and per-stage solver outcomes (`stage_index`, `solver_status` $\in \{\text{OPTIMAL}, \text{FEASIBLE}, \text{INFEASIBLE}, \text{UNKNOWN}, \text{MODEL\_INVALID}\}$, `proven_bound`, `elapsed_ms`).
- **Pending Physical Schema Decisions:** Exact SQLite/PostgreSQL DDL types, composite indexes, and whether `solver_stage_results` and `worker_slot_states` are stored as normalized tables or validated JSON columns remain **pending human approval**.
