"""B02-C acceptance through migrated SQLite, fixture contracts, imports and scoped reads."""
import hashlib
import json
import sqlite3
from pathlib import Path

import pandas as pd
import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from smogshift.core.contracts import WageProjection
from smogshift.core.inputs import MAX_INT, OptimizationInput
from smogshift.database.models import IndustryProfile, OptimizationRun, Organization, Worker, WorkerPayTerm, WageProjectionRecord, Snapshot
from smogshift.database.repository import OrganizationRepository
from smogshift.database.session import create_sqlite_engine
from smogshift.fixtures.synthetic import APPROVED_INDUSTRIES, generate_industry_fixture
from smogshift.services.imports import mapping_review_token, propose_column_mapping, validate_worker_import
from smogshift.services.snapshots import require_optimization_ready
from test_b02_final_corrections import populated_db


def migrate(path, revision):
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, revision)


@pytest.mark.parametrize("existing", [False, True])
def test_fresh_and_empty_upgrade(tmp_path, existing):
    path = tmp_path / "round1.db"
    if existing:
        migrate(path, "0001")
    migrate(path, "head")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0002",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("table", ["worker_pay_terms", "wage_projections", "disruption_ledger"])
def test_financial_preflight_is_side_effect_free(tmp_path, table):
    path = tmp_path / "legacy.db"
    migrate(path, "0001")
    # Seed a consistent legacy parent graph using the old database's own FK metadata.
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        seeded = set()

        def seed(name):
            if name in seeded:
                return
            fields = db.execute(f"PRAGMA table_info({name})").fetchall()
            refs = db.execute(f"PRAGMA foreign_key_list({name})").fetchall()
            for ref in refs:
                seed(ref[2])
            values = {c[1]: (1 if c[2] in {"INTEGER", "FLOAT", "BOOLEAN"} else "legacy") for c in fields}
            for ref in refs:
                values[ref[3]] = db.execute(f"SELECT {ref[4]} FROM {ref[2]}").fetchone()[0]
            if "validation_status" in values:
                values["validation_status"] = "draft"
            db.execute(f"INSERT INTO {name} VALUES ({','.join('?' for _ in values)})", list(values.values()))
            seeded.add(name)

        seed(table)
        db.commit()
        before = list(db.iterdump())
    with pytest.raises(RuntimeError, match=f"reconciliation required: {table}"):
        migrate(path, "head")
    with sqlite3.connect(path) as db:
        assert list(db.iterdump()) == before


@pytest.mark.parametrize("industry", APPROVED_INDUSTRIES)
@pytest.mark.parametrize("small", [True, False])
def test_all_fixture_contracts(industry, small):
    data = generate_industry_fixture(industry, small=small)
    inputs = OptimizationInput.model_validate(data)
    assert inputs.canonical_payload() == OptimizationInput.model_validate_json(json.dumps(data)).canonical_payload()
    assert len(inputs.scenarios) == (3 if small else 5)
    assert len({tuple(next(iter(s.pm25_tenths_ug_m3.values()))) for s in inputs.scenarios}) == len(inputs.scenarios)
    assert all(s.calibration_status == "illustrative" for s in inputs.scenarios)


@pytest.mark.parametrize("damage", [
    lambda d: d.pop("policy_version"), lambda d: d.update(slot_minutes=60),
    lambda d: d["workers"].append(d["workers"][0]),
    lambda d: d["workers"][0].update(baseline_pay_paise=True),
    lambda d: d["workers"][0].update(available_until="07:30"),
    lambda d: d["workers"][0].update(home_zone_id="?"),
    lambda d: d["workers"][0].update(hourly_rate_paise=MAX_INT, rate_paise=MAX_INT),
    lambda d: d["scenarios"][0].update(scenario_name="HOLDOUT_double_peak"),
    lambda d: d["workers"][0].update(pay_terms_reference=None),
    lambda d: d["workers"][0].update(history_ug_h_m3=[-1.] * 7),
    lambda d: d["tasks"][0].update(duration_minutes=31),
    lambda d: d["tasks"][0].update(zone_id="?"),
    lambda d: d["tasks"][0].update(eligibility=["eligible"]),
    lambda d: d["tasks"][0].update(resource_demand={"missing": 1}),
    lambda d: d["dependencies"].append(dict(predecessor_task_id=d["tasks"][1]["task_id"],
                                            successor_task_id=d["tasks"][0]["task_id"], lag_slots=0)),
    lambda d: d["baseline_assignments"].append(d["baseline_assignments"][0]),
    lambda d: d["scenarios"][0].update(is_base=False),
    lambda d: next(iter(d["scenarios"][0]["pm25_tenths_ug_m3"].values())).pop(),
    lambda d: next(iter(d["scenarios"][0]["pm25_tenths_ug_m3"].values())).__setitem__(0, MAX_INT),
    lambda d: d["travel_slots"].pop(next(iter(d["travel_slots"]))),
])
def test_incomplete_or_invalid_input_rejected(damage):
    data = generate_industry_fixture("Construction", small=True)
    damage(data)
    with pytest.raises(ValidationError):
        OptimizationInput.model_validate(data)


def test_snapshot_roundtrip_integrity_and_scope(tmp_path):
    path = tmp_path / "inputs.db"
    migrate(path, "head")
    engine = create_sqlite_engine(f"sqlite:///{path}")
    payload = generate_industry_fixture("Security")
    org = payload["organization_id"]
    with Session(engine) as session:
        session.add(IndustryProfile(industry_id="IND005", industry_name="Security"))
        session.add_all([Organization(organization_id=k, organization_name=k, industry_id="IND005") for k in (org, "other")])
        session.commit()
        repo = OrganizationRepository(session, org)
        other = OrganizationRepository(session, "other")
        snap = repo.save_input("one", payload)
        payload["tasks"].reverse()
        assert repo.save_input("two", payload).content_sha256 == snap.content_sha256
        assert repo.ready_input("one").industry == "Security"
        assert len(repo.list(Snapshot)) == 2
        assert other.list(Snapshot) == []
        with pytest.raises(LookupError):
            other.ready_input("one")
        with pytest.raises(ValueError, match="organization mismatch"):
            other.save_input("three", payload)
        with pytest.raises(ValueError, match="organization-owned"):
            other.list(IndustryProfile)
        with pytest.raises(ValueError, match="scope"):
            OrganizationRepository(session, "")
        session.expunge(snap)
        snap.content_sha256 = "f" * 64
        with pytest.raises(ValueError, match="hash mismatch"):
            require_optimization_ready(snap)
        snap.canonical_payload_json = '{"organization_id":"other"}'
        snap.content_sha256 = hashlib.sha256(snap.canonical_payload_json.encode()).hexdigest()
        with pytest.raises(ValidationError):
            require_optimization_ready(snap)
    engine.dispose()


@pytest.mark.parametrize("baseline,owed,projected,gap,cap,bps", [
    (0, 60, 60, 0, 0, None), (100, 10, 20, 80, 20, 8000), (100, 0, 150, 0, 100, 0),
    (MAX_INT, MAX_INT, MAX_INT, 0, MAX_INT, 0),
])
def test_persisted_financial_bounds(populated_db, baseline, owed, projected, gap, cap, bps):
    engine, _ = populated_db
    with Session(engine) as session:
        record = session.get(WageProjectionRecord, "wage_projections_A")
        record.expected_pay_paise, record.owed_pay_paise = baseline, owed
        record.projected_retained_pay_paise, record.potential_income_gap_paise = projected, gap
        session.flush()
        session.refresh(record)
        assert (record.capped_baseline_preserved_paise, record.loss_ratio_bps) == (cap, bps)


@pytest.mark.parametrize("changes", [
    {"owed_pay_paise": 2}, {"expected_pay_paise": -1}, {"potential_income_gap_paise": 1},
    {"projected_retained_pay_paise": 1.5}, {"owed_pay_paise": None},
])
def test_database_checks_projection_updates(populated_db, changes):
    engine, _ = populated_db
    with engine.connect() as conn, pytest.raises(IntegrityError):
        conn.execute(update(WageProjectionRecord).values(**changes))


def test_unknown_pay_terms_stay_unknown(populated_db):
    engine, rows = populated_db
    with Session(engine) as session:
        term = WorkerPayTerm(pay_terms_id="unknown", worker_id="workers_A", organization_id="organizations_A",
                             pay_type="daily", effective_from="2026-01-01")
        session.add(term)
        session.flush()
        assert term.verification_status == "unknown"
        assert term.guaranteed_pay_paise is None and term.partial_day_policy is None
        term.verification_status = "verified"
        with pytest.raises(IntegrityError):
            session.flush()


def test_fuzzy_mapping_requires_review():
    df = pd.DataFrame([{"EMP ID": "W", "display_nme": "A", "hourly_rate_paise": 1, "baseline_paise": 0}])
    mapping = propose_column_mapping(list(df))
    assert propose_column_mapping(["id", "name"], kind="task") == {"id": "task_id", "name": "task_name"}
    assert mapping["display_nme"] == "display_name" and mapping["EMP ID"] == "worker_id"
    assert mapping == propose_column_mapping(list(reversed(df.columns)))
    assert propose_column_mapping(["misc"]) == {"misc": "misc"}
    token = mapping_review_token(list(df), mapping)
    with pytest.raises(ValueError, match="Human confirmation"):
        validate_worker_import(df, mapping=mapping, review_token=token)
    assert validate_worker_import(df, mapping=mapping, review_token=token, confirmed=True)[0]["worker_id"] == "W"

def test_d106_plan_ratios_use_frozen_complete_cohort(populated_db):
    engine, _ = populated_db
    org, plan = "organizations_A", "candidate_plans_A"
    payload = generate_industry_fixture("Construction", small=True)
    payload.update(organization_id=org, baseline_assignments=[])
    payload["workers"] = payload["workers"][:2]
    for wid, worker in zip(("workers_A", "extra_worker"), payload["workers"]):
        worker.update(worker_id=wid, baseline_pay_paise=60000, guaranteed_pay_paise=0)
    with Session(engine) as session:
        repo = OrganizationRepository(session, org)
        snapshot = repo.save_input("d106_case", payload)
        session.get(OptimizationRun, "optimization_runs_A").input_snapshot_hash = snapshot.content_sha256
        session.add(Worker(worker_id="extra_worker", organization_id=org, display_name="Second", home_site_id="worksites_A"))
        first = session.get(WageProjectionRecord, "wage_projections_A")
        first.expected_pay_paise, first.owed_pay_paise = 60000, 0
        first.projected_retained_pay_paise, first.potential_income_gap_paise = 120000, 0
        session.flush()
        assert repo.plan_pay_ratios(plan) == {"bpr_pct": None, "wpr_pct": None}
        second = WageProjection(worker_id="extra_worker", baseline_pay_paise=60000, owed_pay_paise=0, projected_pay_paise=0)
        with pytest.raises(ValueError, match="baseline"):
            repo.add_projection("wrong", plan, second.model_copy(update={"baseline_pay_paise": 1}))
        repo.add_projection("second_projection", plan, second)
        assert repo.plan_pay_ratios(plan) == {"bpr_pct": 50., "wpr_pct": 100.}
        first.projected_retained_pay_paise = 180000
        session.flush()
        assert repo.plan_pay_ratios(plan) == {"bpr_pct": 50., "wpr_pct": 150.}
        with pytest.raises(LookupError):
            OrganizationRepository(session, "organizations_B").plan_pay_ratios(plan)

def test_upgrade_preserves_existing_draft_and_triggers(tmp_path):
    path = tmp_path / "draft.db"
    migrate(path, "0001")
    engine = create_sqlite_engine(f"sqlite:///{path}")
    with Session(engine) as session:
        session.add(IndustryProfile(industry_id="IND001", industry_name="Construction"))
        session.add(Organization(organization_id="org", organization_name="Organization", industry_id="IND001"))
        session.add(Snapshot(snapshot_id="old", organization_id="org", content_sha256="a"*64, canonical_payload_json="{}"))
        session.commit()
    migrate(path, "head")
    with Session(engine) as session:
        snapshot = session.get(Snapshot, "old")
        assert (snapshot.content_sha256, snapshot.canonical_payload_json) == ("a"*64, "{}")
        with pytest.raises(ValueError, match="draft"):
            require_optimization_ready(snapshot)
        with pytest.raises(IntegrityError, match="immutable"):
            session.execute(update(Snapshot).values(validation_status="draft"))
    engine.dispose()

def test_known_zero_and_unknown_pay_remain_distinct():
    data = generate_industry_fixture("Security", small=True)
    worker = data["workers"][0]
    worker.update(rate_paise=None, hourly_rate_paise=None, pay_type="unknown", pay_terms_reference=None,
                  guaranteed_pay_paise=None, baseline_pay_paise=None)
    assert OptimizationInput.model_validate(data).workers[0].guaranteed_pay_paise is None
    assert OptimizationInput.model_validate(data).workers[1].guaranteed_pay_paise == 0


@pytest.mark.parametrize("amount", [True, 0.5, "100", MAX_INT + 1])
def test_wage_projection_requires_signed_64_bit_integer_paise(amount):
    with pytest.raises(ValidationError):
        WageProjection(worker_id="W", baseline_pay_paise=amount, owed_pay_paise=0, projected_pay_paise=0)
