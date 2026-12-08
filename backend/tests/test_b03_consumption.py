"""B03 integrity acceptance through migrated SQLite and actual operational consumption."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, update, delete, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from smogshift.database.models import (
    Base, IndustryProfile, Organization, Worksite, WorkZone, Worker, Task,
    ForecastSnapshot, EnvironmentReading, ScenarioSet, PollutionScenario, ScenarioConcentration,
    RegulatoryDocument, RegulatoryRule, RegulatoryChange, RegulatoryReview, OperationalBinding,
    TaskEligibilityDecision,
)
from smogshift.database.repository import OrganizationRepository
from smogshift.database.session import create_sqlite_engine
from smogshift.services.snapshots import create_validated_snapshot, require_operational_ready
from smogshift.services.operational import bind_operational_snapshot
from smogshift.services.regulatory_review import record_review
from smogshift.services.b03_persistence import persist_b03_ingestion


NOW = datetime(2026, 12, 8, 2, 30, tzinfo=timezone.utc)


@pytest.fixture
def operational(tmp_path):
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    path = tmp_path / "operational.db"
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, "0002")
    engine = create_sqlite_engine(f"sqlite:///{path}")
    # Migration 0003 must preserve existing unsupported financial records and metadata.
    with engine.begin() as conn:
        conn.execute(IndustryProfile.__table__.insert().values(industry_id="IND001", industry_name="Construction"))
        conn.execute(Organization.__table__.insert().values(organization_id="O", organization_name="Org", industry_id="IND001"))
    command.upgrade(cfg, "head")
    with Session(engine) as session:
        session.add(Worksite(site_id="SITE", organization_id="O", site_name="Site", latitude=28.6,
                             longitude=77.2, jurisdiction_id="J"))
        session.flush()
        session.add(WorkZone(zone_id="ZONE", site_id="SITE", organization_id="O", zone_name="Outdoor", environment_type="outdoor"))
        session.add(Worker(worker_id="W", organization_id="O", home_site_id="SITE", record_source="manual"))
        session.flush()
        session.add(Task(task_id="T", organization_id="O", site_id="SITE", zone_id="ZONE",
                         task_name="Inspection", task_category="inspection", duration_minutes=30, required_workers=1))
        session.add(ForecastSnapshot(forecast_id="F", provider="open-meteo", model_name="cams_global",
            requested_lat=28.6, requested_lon=77.2, fetched_at=NOW, model_run_at=NOW.isoformat(),
            native_resolution_km=40., native_interval_minutes=180, response_interval_minutes=60,
            raw_payload_hash="a"*64, source_url="https://air-quality-api.open-meteo.com/v1/air-quality"))
        session.add(RegulatoryDocument(document_id="D", authority="Authority", document_title="Inspection order",
            document_number="1", issued_at="2026-12-08", effective_from="2026-12-08", jurisdiction_id="J",
            official_url="https://caqm.nic.in/order.pdf", document_hash="b"*64, retrieved_at=NOW,
            verification_status="pending"))
        session.flush()
        session.add(ScenarioSet(scenario_set_id="SS", base_forecast_id="F", generator_version="v1",
                                calibration_status="illustrative"))
        session.add(RegulatoryRule(rule_id="R", document_id="D", industry_id="IND001",
            task_category="inspection", effect="conditionally_allow", applicable_zone_types='["outdoor"]',
            effective_from="2026-12-08", citation_location="Page 1", rule_version="1"))
        session.flush()
        session.add(PollutionScenario(scenario_id="BASE", scenario_set_id="SS", scenario_name="base",
                                       scenario_type="base", is_base=True))
        session.flush()
        for slot in range(2):
            at = NOW + timedelta(minutes=30*slot)
            session.add(EnvironmentReading(reading_id=f"E{slot}", organization_id="O", forecast_id="F",
                site_id="SITE", zone_id="ZONE", valid_from=at.isoformat(),
                valid_until=(at+timedelta(minutes=30)).isoformat(), concentration=140.,
                source_type="forecast", quality_status="valid", coverage_scope="regional",
                provenance_reference="https://air-quality-api.open-meteo.com/v1/air-quality"))
            session.add(ScenarioConcentration(conc_id=f"C{slot}", organization_id="O", scenario_id="BASE",
                zone_id="ZONE", slot_index=slot, concentration=140., provenance_reference="SS"))
        session.commit()
        payload = dict(schema_version="v5.0", policy_version="p1", regulatory_reference="D",
            forecast_reference="F", scenario_set_version="v1", history_methodology="unknown",
            organization_id="O", site_id="SITE", horizon_start=NOW.isoformat(), timezone="Asia/Kolkata",
            provenance="manual", industry="Construction", industry_id="IND001", fixture_tier=None, seed=None,
            slot_minutes=30, slot_count=2,
            workers=[dict(worker_id="W", display_name="Worker", qualification_reference="qualification-review-1",
                skills=["inspection"], available_from="08:00", available_until="09:00",
                hourly_rate_paise=None, baseline_pay_paise=None, guaranteed_pay_paise=None, pay_type="unknown",
                pay_terms_reference=None, rate_paise=None, paid_break_policy=None, partial_day_policy=None,
                pay_rounding=None, home_zone_id="ZONE", maximum_continuous_slots=2, minimum_break_slots=0,
                maximum_work_minutes=60, prohibited_zones=[], history_ug_h_m3=[None]*7)],
            tasks=[dict(task_id="T", task_name="Inspection", zone_type="outdoor", zone_id="ZONE",
                required_skill="inspection", duration_minutes=30, required_workers=1, priority=1,
                earliest_slot=0, end_slot=2, eligibility=["eligible"]*2, resource_demand={},
                alternative_paid_work=False, backlog_ready=False, essential=False, fixed_crew=False,
                splittable=False, minimum_segment_slots=1, role_requirements={})],
            zones=[dict(zone_id="ZONE", zone_type="outdoor", capacity=1)], resources={},
            travel_slots={"ZONE":{"ZONE":0}}, dependencies=[], baseline_assignments=[],
            scenarios=[dict(scenario_name="base", is_base=True, calibration_status="illustrative",
                source_reference="SS", pm25_tenths_ug_m3={"ZONE":[1400,1400]})])
        review = dict(review_id="RV", organization_id="O", site_id="SITE", jurisdiction_id="J",
            reviewer_id="reviewer-1", evidence_reference="signed-review/1", reviewed_at=NOW,
            valid_from=NOW.isoformat(), valid_until=(NOW+timedelta(hours=1)).isoformat(),
            document_hashes={"D":"b"*64}, rule_outcomes={"R":dict(activation="active",
                conditional="satisfied", evidence="inspection permit checked, page 1")},
            coverage={"T":[["R"],["R"]]})
        yield session, payload, review
    engine.dispose()


def prepare(session, payload, review):
    record_review(session, **review)
    snapshot = create_validated_snapshot(session, "SNAP", "O", payload)
    bind_operational_snapshot(session, snapshot, review_id="RV", scenario_set_id="SS", now=NOW)
    session.commit()
    return snapshot


def test_positive_consumption_and_immutable_binding(operational):
    session, payload, review = operational
    snap = prepare(session, payload, review)
    assert OrganizationRepository(session, "O").ready_operational_input("SNAP", now=NOW).tasks[0].eligibility == ["eligible"]*2
    with pytest.raises(ValueError, match="organization"):
        require_operational_ready(session, snap, "OTHER", now=NOW)
    with pytest.raises(IntegrityError, match="immutable"):
        session.execute(update(OperationalBinding).values(source_version="x"))
    session.rollback()


@pytest.mark.parametrize("damage", ["missing_reading","bad_reading","scenario","base_link","rule_version",
                                    "new_order","revocation","supersession","eligibility","worker_source"])
def test_source_changes_block_actual_consumption(operational, damage):
    session, payload, review = operational
    snap = prepare(session, payload, review)
    if damage == "missing_reading":
        session.execute(delete(EnvironmentReading).where(EnvironmentReading.reading_id=="E0"))
    elif damage == "bad_reading":
        session.execute(update(EnvironmentReading).values(concentration=None))
    elif damage == "scenario":
        session.execute(update(ScenarioConcentration).values(concentration=141.))
    elif damage == "base_link":
        session.execute(update(ScenarioSet).values(generator_version="changed"))
    elif damage == "rule_version":
        session.execute(update(RegulatoryRule).values(rule_version="2"))
    elif damage == "eligibility":
        session.execute(update(TaskEligibilityDecision).values(status="prohibited"))
    elif damage == "worker_source":
        session.execute(update(Worker).values(record_source="synthetic"))
    else:
        session.add(RegulatoryDocument(document_id="D2", authority="Authority", document_title="New order",
            document_number="2", issued_at="2026-12-08", effective_from="2026-12-08", jurisdiction_id="J",
            official_url="https://caqm.nic.in/new.pdf", document_hash="c"*64, retrieved_at=NOW))
        session.flush()
        if damage != "new_order":
            session.add(RegulatoryChange(change_id="CHANGE", jurisdiction_id="J", source_document_id="D2",
                affected_document_id="D", relationship="revokes" if damage=="revocation" else "supersedes",
                evidence_reference="new order page 1"))
    session.commit()
    with pytest.raises(ValueError):
        require_operational_ready(session, snap, "O", now=NOW)


@pytest.mark.parametrize("damage", ["empty_coverage","unresolved","no_reviewer","bad_hash","foreign_site"])
def test_review_fail_closed(operational, damage):
    session, payload, review = operational
    if damage == "empty_coverage":
        review["coverage"] = {}
    elif damage == "unresolved":
        review["rule_outcomes"]["R"]["conditional"] = "unresolved"
    elif damage == "no_reviewer":
        review["reviewer_id"] = ""
    elif damage == "bad_hash":
        review["document_hashes"]["D"] = "c"*64
    else:
        review["organization_id"] = "OTHER"
    with pytest.raises(ValueError):
        prepare(session, payload, review)


def test_unsupported_and_relabelled_snapshots_blocked(operational):
    session, payload, review = operational
    old = create_validated_snapshot(session, "OLD", "O", payload)
    with pytest.raises(ValueError, match="binding"):
        require_operational_ready(session, old, "O", now=NOW)
    payload["workers"][0]["qualification_reference"] = "synthetic:qualification"
    with pytest.raises(ValueError, match="simulation-only"):
        prepare(session, payload, review)


def test_freshness_boundary(operational):
    session, payload, review = operational
    snap = prepare(session, payload, review)
    assert require_operational_ready(session, snap, "O", now=NOW+timedelta(hours=1))
    with pytest.raises(ValueError, match="stale"):
        require_operational_ready(session, snap, "O", now=NOW+timedelta(hours=1, microseconds=1))


@pytest.mark.parametrize("verified,activation", [("verified","pending"),("pending","active")])
def test_ingestion_rejects_asserted_authority_before_writes(operational, verified, activation):
    session, _, _ = operational
    with pytest.raises(ValueError, match="reviewed evidence"):
        persist_b03_ingestion(session, organization_id="O", forecast_record={}, slots=[], site_id="SITE",
            zone_id="ZONE", scenario_set_record={}, scenarios=[],
            reg_document_record={"verification_status":verified}, reg_rules=[],
            reg_activations=[{"status":activation}], eligibility_decisions=[])
    assert session.scalars(select(ForecastSnapshot)).all()[0].forecast_id == "F"


def test_omitted_prohibition_cannot_be_hidden_by_review(operational):
    session, payload, review = operational
    session.add(RegulatoryRule(rule_id="OMITTED", document_id="D", industry_id="IND001",
        task_category="inspection", effect="prohibit", applicable_zone_types='["outdoor"]',
        effective_from="2026-12-08", citation_location="Page 2", rule_version="1"))
    session.commit()
    with pytest.raises(ValueError, match="omits applicable"):
        prepare(session, payload, review)


def test_empty_and_conditional_rules_fail_closed():
    from smogshift.services.eligibility import evaluate_task_eligibility
    args = dict(task_id="T", task_category="inspection", zone_type="outdoor",
                jurisdiction_id="J", at_date="2026-12-08", regulatory_fresh=True)
    assert evaluate_task_eligibility(**args, rules=[])["status"] == "review"
    rule = dict(rule_id="R", jurisdiction_id="J", task_category="inspection",
                applicable_zone_types=["outdoor"], verification_status="verified",
                activation_status="active", effect="conditionally_allow")
    assert evaluate_task_eligibility(**args, rules=[rule])["status"] == "review"

def test_expired_document_blocks_new_binding(operational):
    session, payload, review = operational
    session.execute(update(RegulatoryDocument).values(effective_until="2026-12-07"))
    session.commit()
    with pytest.raises(ValueError, match="effective interval"):
        prepare(session, payload, review)


def test_legal_date_uses_jurisdiction_timezone():
    from smogshift.services.eligibility import effective_time
    assert effective_time("2026-12-08").astimezone(timezone.utc) == datetime(2026,12,7,18,30,tzinfo=timezone.utc)
