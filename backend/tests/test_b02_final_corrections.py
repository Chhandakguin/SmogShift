"""B02 final correction regressions: database writes, review binding and draft gates."""
from datetime import datetime, timezone

import pandas as pd
import pytest
from sqlalchemy import insert, update, select, Integer, Float, Boolean, DateTime
from sqlalchemy.exc import IntegrityError

from smogshift.database.models import Base, CandidatePlan, SolverStageResult, Snapshot
from smogshift.database.session import create_sqlite_engine
from smogshift.services.imports import (
    validate_worker_import, validate_task_import, propose_column_mapping, mapping_review_token,
)
from smogshift.services.snapshots import require_optimization_ready
from test_b02_integration import _upgrade_fresh_db


@pytest.fixture(scope="module")
def populated_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("isolation") / "isolation.db"
    _upgrade_fresh_db(path)
    engine = create_sqlite_engine(f"sqlite:///{path}")
    rows = {}
    needed = {t for row in ORG_REFERENCES for t in (row[0], row[2])} | {"snapshots"}
    by_name = {t.name: t for t in Base.metadata.sorted_tables}
    changed = True
    while changed:
        changed = False
        for name in list(needed):
            for fk in by_name[name].foreign_keys:
                if fk.column.table.name not in needed:
                    needed.add(fk.column.table.name)
                    changed = True

    # Populate both organizations with valid records for the FK acceptance matrix and its dependencies.
    with engine.begin() as connection:
        for table in Base.metadata.sorted_tables:
            if table.name not in needed:
                continue
            for org in ("A", "B"):
                row = {}
                for col in table.columns:
                    if col.computed is not None:
                        continue
                    if col.name == "relationship":
                        row[col.name] = "supersedes"
                    elif col.name == "potential_income_gap_paise":
                        row[col.name] = 0
                    elif col.foreign_keys:
                        fk = next(iter(col.foreign_keys))
                        row[col.name] = rows[(fk.column.table.name, org)][fk.column.name]
                    elif col.name == "organization_id":
                        row[col.name] = f"organizations_{org}"
                    elif col.primary_key:
                        row[col.name] = f"{table.name}_{org}"
                    elif col.name == "validation_status":
                        row[col.name] = "draft"
                    elif col.name == "solver_status":
                        row[col.name] = "FEASIBLE"
                    elif col.name == "direction":
                        row[col.name] = "min"
                    elif isinstance(col.type, Boolean):
                        row[col.name] = True
                    elif isinstance(col.type, Integer):
                        row[col.name] = 1
                    elif isinstance(col.type, Float):
                        row[col.name] = 1.0
                    elif isinstance(col.type, DateTime):
                        row[col.name] = datetime.now(timezone.utc)
                    else:
                        row[col.name] = f"test_{org}"
                connection.execute(insert(table).values(**row))
                rows[(table.name, org)] = row
    yield engine, rows
    engine.dispose()


# Fixed acceptance matrix: removing a constraint must not silently remove its test.
ORG_REFERENCES = [
    ("candidate_plans", "run_id", "optimization_runs", "run_id"),
    ("work_zones", "site_id", "worksites", "site_id"),
    ("workers", "home_site_id", "worksites", "site_id"),
    ("environment_readings", "site_id", "worksites", "site_id"),
    ("environment_readings", "zone_id", "work_zones", "zone_id"),
    ("plan_approvals", "plan_id", "candidate_plans", "plan_id"),
    ("plan_scenario_metrics", "plan_id", "candidate_plans", "plan_id"),
    ("scenario_concentrations", "zone_id", "work_zones", "zone_id"),
    ("solver_stage_results", "plan_id", "candidate_plans", "plan_id"),
    ("tasks", "site_id", "worksites", "site_id"),
    ("tasks", "zone_id", "work_zones", "zone_id"),
    ("wage_projections", "plan_id", "candidate_plans", "plan_id"),
    ("wage_projections", "worker_id", "workers", "worker_id"),
    ("worker_availability", "worker_id", "workers", "worker_id"),
    ("worker_duty_restrictions", "worker_id", "workers", "worker_id"),
    ("worker_exposure_history", "worker_id", "workers", "worker_id"),
    ("worker_pay_terms", "worker_id", "workers", "worker_id"),
    ("worker_skills", "worker_id", "workers", "worker_id"),
    ("worker_slot_states", "location_zone_id", "work_zones", "zone_id"),
    ("worker_slot_states", "plan_id", "candidate_plans", "plan_id"),
    ("worker_slot_states", "worker_id", "workers", "worker_id"),
    ("baseline_assignments", "task_id", "tasks", "task_id"),
    ("baseline_assignments", "worker_id", "workers", "worker_id"),
    ("disruption_ledger", "task_id", "tasks", "task_id"),
    ("disruption_ledger", "worker_id", "workers", "worker_id"),
    ("plan_assignments", "plan_id", "candidate_plans", "plan_id"),
    ("plan_assignments", "task_id", "tasks", "task_id"),
    ("plan_assignments", "worker_id", "workers", "worker_id"),
    ("plan_assignments", "zone_id", "work_zones", "zone_id"),
    ("task_dependencies", "predecessor_task_id", "tasks", "task_id"),
    ("task_dependencies", "successor_task_id", "tasks", "task_id"),
    ("task_eligibility_decisions", "task_id", "tasks", "task_id"),
    ("task_skill_requirements", "task_id", "tasks", "task_id"),
]


@pytest.mark.parametrize("table_name,column,parent,key", ORG_REFERENCES)
@pytest.mark.parametrize("operation", ["insert", "update"])
def test_database_rejects_cross_organization_reference(populated_db, table_name, column, parent, key, operation):
    engine, rows = populated_db
    table = Base.metadata.tables[table_name]
    pk = list(table.primary_key)[0].name
    row = dict(rows[(table_name, "A")])
    row[column] = rows[(parent, "B")][key]
    with engine.connect() as connection:
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            if operation == "insert":
                row[pk] = "cross_org_attempt"
                if "stage_index" in row:
                    row["stage_index"] = 99
                if "slot_index" in row:
                    row["slot_index"] = 99
                connection.execute(insert(table).values(**row))
            else:
                changes = {column: row[column]}
                # Avoid an unrelated unique-stage failure masking tenant FK enforcement.
                if "stage_index" in row:
                    changes["stage_index"] = 99
                connection.execute(update(table).where(table.c[pk] == rows[(table_name, "A")][pk]).values(changes))
        connection.rollback()


def test_target_and_stage_round_trip(populated_db):
    engine, rows = populated_db
    with engine.begin() as connection:
        connection.execute(update(CandidatePlan).where(CandidatePlan.plan_id == "candidate_plans_A").values(
            target_b_paise=60000, target_u_slots=18, target_t_score=25))
        connection.execute(update(SolverStageResult).where(SolverStageResult.stage_result_id == "solver_stage_results_A").values(
            stage_index=2, solver_status="FEASIBLE", objective_value=120, proven_bound=100, elapsed_ms=37))
        plan = connection.execute(select(CandidatePlan.__table__).where(CandidatePlan.plan_id == "candidate_plans_A")).mappings().one()
        assert (plan["target_b_paise"], plan["target_u_slots"], plan["target_t_score"]) == (60000, 18, 25)
        stage = connection.execute(select(SolverStageResult.__table__).where(SolverStageResult.stage_result_id == "solver_stage_results_A")).mappings().one()
        assert tuple(stage[k] for k in ("stage_index", "solver_status", "objective_value", "proven_bound", "elapsed_ms")) == (2, "FEASIBLE", 120, 100, 37)


@pytest.mark.parametrize("field,value", [("target_b_paise", -1), ("target_u_slots", -1), ("target_t_score", -1)])
def test_reject_invalid_candidate_target(populated_db, field, value):
    engine, _ = populated_db
    with engine.begin() as connection:
        with pytest.raises(IntegrityError):
            connection.execute(update(CandidatePlan).values({field: value}))


@pytest.mark.parametrize("field,value", [("solver_status", "SUCCESS"), ("stage_index", -1), ("elapsed_ms", -1)])
def test_reject_invalid_stage(populated_db, field, value):
    engine, _ = populated_db
    with engine.begin() as connection:
        with pytest.raises(IntegrityError):
            connection.execute(update(SolverStageResult).values({field: value}))


def worker_frame(value=100):
    return pd.DataFrame([dict(worker_id="W", display_name="Worker", hourly_rate_paise=value, baseline_pay_paise=100)])


@pytest.mark.parametrize("validator,df", [
    (validate_worker_import, worker_frame()),
    (validate_task_import, pd.DataFrame([dict(task_id="T", task_name="Task", duration_minutes=30, required_workers=1)])),
])
def test_import_confirmation_bound_to_review(validator, df):
    mapping = propose_column_mapping(list(df.columns))
    token = mapping_review_token(list(df.columns), mapping)
    with pytest.raises(ValueError, match="Human confirmation"):
        validator(df)
    with pytest.raises(ValueError, match="Reviewed mapping"):
        validator(df, confirmed=True)
    assert validator(df, confirmed=True, mapping=mapping, review_token=token)
    altered = dict(mapping)
    altered[next(iter(altered))] = "different_field"
    with pytest.raises(ValueError, match="changed"):
        validator(df, confirmed=True, mapping=altered, review_token=token)
    with pytest.raises(ValueError, match="changed"):
        validator(df[df.columns[::-1]], confirmed=True, mapping=mapping, review_token=token)


@pytest.mark.parametrize("columns", [["id", "worker_id"], ["worker_id", "worker_id"], ["name", "display_name"]])
def test_ambiguous_mapping_rejected(columns):
    with pytest.raises(ValueError, match="Ambiguous"):
        mapping_review_token(columns, propose_column_mapping(columns))


@pytest.mark.parametrize("value", [True, 1.5, float("nan"), float("inf"), float("-inf"), None, "garbage", "1.2", 2**63])
@pytest.mark.parametrize("kind", ["worker", "task"])
def test_invalid_numeric_imports(value, kind):
    if kind == "worker":
        df, validator = worker_frame(value), validate_worker_import
    else:
        df = pd.DataFrame([dict(task_id="T", task_name="Task", duration_minutes=value, required_workers=1)])
        validator = validate_task_import
    mapping = propose_column_mapping(list(df.columns))
    with pytest.raises(ValueError, match="invalid integer"):
        validator(df, confirmed=True, mapping=mapping, review_token=mapping_review_token(list(df.columns), mapping))


def test_draft_cannot_claim_optimization_readiness(populated_db):
    engine, rows = populated_db
    snapshot = Snapshot(**rows[("snapshots", "A")])
    with pytest.raises(ValueError, match="draft"):
        require_optimization_ready(snapshot)
    forged = dict(rows[("snapshots", "A")], snapshot_id="forged", validation_status="validated")
    with engine.begin() as connection:
        with pytest.raises(IntegrityError, match="CHECK"):
            connection.execute(insert(Snapshot).values(**forged))
