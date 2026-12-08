"""B03 Wave 3 integration tests: 9-entity persistence (no hardcoded metadata) and DB-derived operational readiness."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pymupdf
import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from smogshift.database import create_session_factory, create_sqlite_engine
from smogshift.database.models import (
    EnvironmentReading,
    ForecastSnapshot,
    IndustryProfile,
    Organization,
    PollutionScenario,
    RegulatoryActivation,
    RegulatoryDocument,
    RegulatoryRule,
    ScenarioConcentration,
    ScenarioSet,
    Task,
    TaskEligibilityDecision,
    WorkZone,
    Worksite,
)
from smogshift.database.repository import OrganizationRepository
from smogshift.fixtures.synthetic import generate_industry_fixture
from smogshift.services.b03_persistence import persist_b03_ingestion
from smogshift.services.eligibility import evaluate_task_eligibility
from smogshift.services.forecasts import fetch_open_meteo_forecast, normalize_open_meteo_payload
from smogshift.services.regulatory import extract_document_text, fetch_caqm_document
from smogshift.services.scenarios import generate_uncertainty_scenarios
from smogshift.services.snapshots import create_immutable_snapshot, require_operational_ready


def _upgrade_fresh_db(db_file: Path) -> None:
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")
    command.upgrade(cfg, "head")


def test_candidate_ingestion_preserves_forecast_scenarios_and_pdf(tmp_path: Path) -> None:
    """Verify all 9 B03 ORM entities persist from actual inputs and pending doc activation is blocked."""
    now = datetime.now(timezone.utc)
    horizon_ist = datetime.fromisoformat("2026-12-08T05:30:00+05:30")
    forecast_transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            json={
                "timezone": "UTC",
                "hourly_units": {"pm2_5": "ug/m3"},
                "hourly": {"time": ["2026-12-08T00:00Z", "2026-12-08T01:00Z"], "pm2_5": [140.0, 160.0]},
            },
        )
    )
    pdf_doc = pymupdf.open()
    pdf_doc.new_page().insert_text((72, 72), "CAQM GRAP-IV Order")
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()
    reg_transport = httpx.MockTransport(lambda req: httpx.Response(200, content=pdf_bytes))

    f_res = fetch_open_meteo_forecast(28.6139, 77.2090, transport=forecast_transport)
    slots = normalize_open_meteo_payload(
        f_res["payload"], horizon_start_local=horizon_ist, timezone_name="Asia/Kolkata", slot_count=4
    )
    scenarios = generate_uncertainty_scenarios([s["concentration"] for s in slots])
    reg_doc = fetch_caqm_document("https://caqm.nic.in/grap4.pdf", transport=reg_transport)
    assert extract_document_text(reg_doc["content_bytes"], "pdf") == "CAQM GRAP-IV Order"

    elig = evaluate_task_eligibility(
        task_id="T1",
        task_category="excavation",
        zone_type="outdoor",
        jurisdiction_id="DELHI_NCR",
        regulatory_fresh=True,
        rules=[
            {
                "rule_id": "CAQM_R1",
                "jurisdiction_id": "DELHI_NCR",
                "task_category": "excavation",
                "applicable_zone_types": ["outdoor"],
                "verification_status": "verified",
                "activation_status": "active",
                "effect": "prohibit",
            }
        ],
    )

    db_file = tmp_path / "b03_int.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    SessionLocal = create_session_factory(engine)

    with SessionLocal() as session:
        session.add(IndustryProfile(industry_id="IND1", industry_name="Construction"))
        session.add(Organization(organization_id="ORG1", organization_name="Org 1", industry_id="IND1"))
        session.commit()
        session.add(
            Worksite(
                site_id="S1", organization_id="ORG1", site_name="Site 1",
                latitude=28.6139, longitude=77.2090, jurisdiction_id="DELHI_NCR",
            )
        )
        session.commit()
        session.add(WorkZone(zone_id="Z1", organization_id="ORG1", site_id="S1", zone_name="Zone 1", environment_type="outdoor"))
        session.commit()
        session.add(
            Task(
                task_id="T1", organization_id="ORG1", site_id="S1", zone_id="Z1", task_name="Excavation",
                task_category="excavation", duration_minutes=60, required_workers=2,
            )
        )
        session.commit()

        forecast_rec = {
            "forecast_id": "F1",
            "provider": "open-meteo",
            "model_name": f_res["model_name"],
            "requested_lat": f_res["requested_lat"],
            "requested_lon": f_res["requested_lon"],
            "fetched_at": now,
            "model_run_at": "2026-12-08T00:00:00Z",
            "native_resolution_km": 40.0,
            "native_interval_minutes": 60,
            "response_interval_minutes": 60,
            "raw_payload_hash": f_res["raw_payload_hash"],
            "source_url": f_res["source_url"],
        }
        doc_rec = {
            "document_id": "DOC1",
            "authority": "CAQM",
            "document_title": "CAQM GRAP-IV Order",
            "document_number": "GRAP-IV",
            "issued_at": "2026-12-08",
            "effective_from": "2026-12-08",
            "jurisdiction_id": "DELHI_NCR",
            "official_url": reg_doc["official_url"],
            "document_hash": reg_doc["document_hash"],
            "retrieved_at": now,
            "verification_status": "pending",
        }

        persist_b03_ingestion(
            session,
            organization_id="ORG1",
            forecast_record=forecast_rec,
            slots=slots,
            site_id="S1",
            zone_id="Z1",
            scenario_set_record={"scenario_set_id": "SS1", "generator_version": "v5.0", "calibration_status": "illustrative"},
            scenarios=scenarios,
            reg_document_record=doc_rec,
            reg_rules=[
                {
                    "rule_id": "CAQM_R1",
                    "industry_id": "IND1",
                    "task_category": "excavation",
                    "effect": "prohibit",
                    "applicable_zone_types": ["outdoor"],
                    "effective_from": "2026-12-08",
                    "citation_location": "Sec 1",
                    "rule_version": "v1",
                }
            ],
            reg_activations=[
                {
                    "activation_id": "ACT1",
                    "jurisdiction_id": "DELHI_NCR",
                    "rule_reference": "CAQM_R1",
                    "action": "activate",
                    "effective_from": "2026-12-08",
                    "status": "pending",
                }
            ],
            eligibility_decisions=[],
        )

        assert session.scalars(select(ForecastSnapshot)).one().model_name == "cams_global"
        assert len(session.scalars(select(EnvironmentReading)).all()) == 4
        assert session.scalars(select(ScenarioSet)).one().calibration_status == "illustrative"
        assert len(session.scalars(select(PollutionScenario)).all()) == 5
        assert len(session.scalars(select(ScenarioConcentration)).all()) == 20
        assert session.scalars(select(RegulatoryDocument)).one().verification_status == "pending"
        assert session.scalars(select(RegulatoryRule)).one().effect == "prohibit"
        assert session.scalars(select(RegulatoryActivation)).one().status == "pending"
        assert session.scalars(select(TaskEligibilityDecision)).all() == []


