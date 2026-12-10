"""IMP-024 synthetic construction demonstration loader (simulation-only)."""
from datetime import datetime, timedelta, timezone

from smogshift.api.security import provision_credential
from smogshift.database.models import (
    ForecastSnapshot, IndustryProfile, Organization, PollutionScenario,
    ScenarioConcentration, ScenarioSet, Task, Worker, Worksite, WorkZone,
)
from smogshift.fixtures.synthetic import generate_industry_fixture


def _auth(v):
    return dict(mode="authorized", value=v, evidence="explicit synthetic assumption")


def _disabled():
    return dict(mode="disabled", value=None, evidence="explicitly inapplicable in this simulation")


def _minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def build_demo_policy(data):
    slots, zones = data["slot_count"], [z["zone_id"] for z in data["zones"]]
    policy = dict(version="solver-policy-v1", simulation_only=True,
                  discovery_floor=dict(b_paise=0, u_slots=1, t_score=1),
                  evidence="synthetic IMP-024 demonstration assumptions",
                  locked_assignments=[], workers=[], tasks=[], travel=[])
    for w in data["workers"]:
        start = _minutes(data["horizon_start"][11:16])
        lo, hi = _minutes(w["available_from"]), _minutes(w["available_until"])
        attendance = [(start + 30 * tt) in range(lo, hi) for tt in range(slots)]
        policy["workers"].append(dict(
            worker_id=w["worker_id"],
            duty=_auth(dict(attendance=attendance, rest_zones=zones, waiting_zones=zones,
                            working_states=["on_task", "travel"], break_trigger_work_slots=99,
                            required_break_slots=w["minimum_break_slots"])),
            pay=_auth(dict(formula="hourly_verified_floor", payable_states=["on_task"], rounding="exact",
                           additive_allowance_paise=0, allowance_evidence="explicit zero")),
            outdoor_limit=_disabled(), exposure_cap_scaled=_disabled(), overtime=_disabled(),
            preferred_slots=_disabled(), comparable_history=False))
    for tk in data["tasks"]:
        policy["tasks"].append(dict(
            task_id=tk["task_id"], team_skills=_auth(tk.get("role_requirements") or {}),
            maximum_segments=_auth(1 if not tk["splittable"] else 4), alternative=_disabled(), backlog=_disabled(),
            preferred_slots=_disabled(),
            scenario_eligibility=_auth({s["scenario_name"]: [True] * slots for s in data["scenarios"]})))
    for a in zones:
        for b in zones:
            if a != b:
                policy["travel"].append(dict(origin=a, destination=b, exposure_zones=[a]))
    return policy


def load_construction_demo(session_factory, *, seed=42, small=True, credential_hours=24):
    data = generate_industry_fixture("Construction", seed=seed, small=small)
    data["organization_id"] = "delhi_ncr_construction_org"
    data["forecast_reference"] = "F1"
    org, site = data["organization_id"], data["site_id"]
    now = datetime.now(timezone.utc)
    with session_factory() as session:
        session.add(IndustryProfile(industry_id=data["industry_id"], industry_name=data["industry"]))
        session.add(Organization(organization_id=org, organization_name=org, industry_id=data["industry_id"]))
        session.commit()
        session.add(Worksite(site_id=site, organization_id=org, site_name=site, latitude=28.6, longitude=77.2, jurisdiction_id="DELHI_NCR"))
        session.commit()
        for z in data["zones"]:
            session.add(WorkZone(zone_id=z["zone_id"], organization_id=org, site_id=site, zone_name=z["zone_id"], environment_type=z["zone_type"]))
        session.commit()
        for w in data["workers"]:
            session.add(Worker(worker_id=w["worker_id"], organization_id=org, display_name=w["display_name"], home_site_id=site))
        for tk in data["tasks"]:
            session.add(Task(task_id=tk["task_id"], organization_id=org, site_id=site, zone_id=tk["zone_id"], task_name=tk["task_name"], task_category="general", duration_minutes=tk["duration_minutes"], required_workers=tk["required_workers"]))
        session.add(ForecastSnapshot(forecast_id="F1", provider="open-meteo", model_name="cams_global",
            requested_lat=28.6, requested_lon=77.2, fetched_at=now, model_run_at="2026-12-08T00:00Z",
            native_resolution_km=40.0, native_interval_minutes=60, response_interval_minutes=60,
            raw_payload_hash="h1", source_url="https://air-quality-api.open-meteo.com"))
        session.commit()
        session.add(ScenarioSet(scenario_set_id="SS1", base_forecast_id="F1", generator_version=data["scenario_set_version"], calibration_status="illustrative"))
        session.commit()
        sc_map = {}
        for idx, sc in enumerate(data["scenarios"]):
            sc_id = f"SC_{idx}"
            sc_map[sc["scenario_name"]] = sc_id
            session.add(PollutionScenario(scenario_id=sc_id, scenario_set_id="SS1", scenario_name=sc["scenario_name"], scenario_type="illustrative", shift_minutes=0, is_base=sc["is_base"]))
        session.flush()
        for sc in data["scenarios"]:
            for z, values in sc["pm25_tenths_ug_m3"].items():
                for tt, value in enumerate(values):
                    session.add(ScenarioConcentration(conc_id=f"{sc_map[sc['scenario_name']]}_{z}_{tt}",
                        organization_id=org, scenario_id=sc_map[sc["scenario_name"]], zone_id=z, slot_index=tt,
                        pollutant="PM2.5", concentration=value / 10, unit="ug/m3", provenance_reference=sc["source_reference"]))
        session.commit()
        expiry = now + timedelta(hours=credential_hours)
        tokens = {role: provision_credential(session, actor_id=f"demo-{role}", organization_id=org, roles=[role], expires_at=expiry)
                  for role in ["supervisor", "reviewer", "approver"]}
        session.commit()
    return {"organization_id": org, "scenario_set_id": "SS1", "inputs": data,
            "policy": build_demo_policy(data), "tokens": tokens, "synthetic": True}

def main():
    import json, os
    from smogshift.database.session import create_session_factory, create_sqlite_engine
    url = os.environ.get("SMOGSHIFT_DATABASE_URL", "sqlite:///./smogshift_demo.db")
    from pathlib import Path as _P
    from alembic import command as _cmd
    from alembic.config import Config as _Cfg
    _root = _P(__file__).resolve().parents[2]
    _cfg = _Cfg(str(_root / "alembic.ini"))
    _cfg.set_main_option("script_location", str(_root / "migrations"))
    _cfg.set_main_option("sqlalchemy.url", url)
    _cmd.upgrade(_cfg, "head")
    factory = create_session_factory(create_sqlite_engine(url))
    result = load_construction_demo(factory)
    print(json.dumps(result, indent=2))
    print("Start API: uvicorn smogshift.api.main:app --factory --port 8000")
    print("Start worker: python -m smogshift.worker.main")
    print("Start frontend: npm.cmd run dev (in frontend/)")

if __name__ == "__main__":
    main()
