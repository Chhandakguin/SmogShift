"""IMP-024 end-to-end: demo loader -> snapshot -> worker -> plans -> WageShield -> copilot."""
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from smogshift.api.main import create_app
from smogshift.database import create_session_factory, create_sqlite_engine
from smogshift.demo import load_construction_demo
from smogshift.worker.main import run_once


@pytest.fixture
def demo_env(tmp_path, monkeypatch):
    monkeypatch.delenv("SMOGSHIFT_GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    path = tmp_path / "imp024.db"
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, "head")
    engine = create_sqlite_engine(f"sqlite:///{path}")
    factory = create_session_factory(engine)
    demo = load_construction_demo(factory)
    with TestClient(create_app(factory)) as client:
        yield client, factory, demo, engine
    engine.dispose()


def test_copilot_route_registered_and_authenticated(demo_env):
    client, _, demo, _ = demo_env
    assert "/copilot/message" in client.get("/openapi.json").json()["paths"]
    assert client.post("/copilot/message", json={"message": "hi"}).status_code == 401
    headers = {"Authorization": "Bearer " + demo["tokens"]["supervisor"]}
    response = client.post("/copilot/message", headers=headers, json={"message": "Summarize verified plan metrics."})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "deterministic_fallback" and body["simulation_only"] is True


def test_full_workflow_snapshot_worker_plans_wageshield_copilot(demo_env):
    client, _, demo, engine = demo_env
    headers = {r: {"Authorization": "Bearer " + t} for r, t in demo["tokens"].items()}
    snap = client.post("/planning/snapshots", headers=headers["supervisor"], json={
        "inputs": demo["inputs"], "policy": demo["policy"], "scenario_set_id": "SS1", "max_targets": 1})
    assert snap.status_code == 201, snap.text
    job = client.post("/planning/runs", headers={**headers["supervisor"], "Idempotency-Key": "imp024-run"},
                      json={"snapshot_id": snap.json()["snapshot_id"]})
    assert job.status_code == 202, job.text
    job_id = job.json()["job_id"]
    assert run_once(str(engine.url), timeout_seconds=120)
    polled = client.get(f"/planning/runs/{job_id}", headers=headers["supervisor"]).json()
    assert polled["status"] in {"completed", "partial"}, polled
    plans = client.get(f"/planning/runs/{job_id}/plans", headers=headers["supervisor"]).json()["plans"]
    assert plans, polled
    plan = plans[0]
    assert plan["validation_status"] == "validated_simulation"
    validated = client.post(f"/plans/{plan['plan_id']}/validate", headers=headers["reviewer"])
    assert validated.status_code == 200 and validated.json()["valid"] is True, validated.text
    wages = client.get(f"/plans/{plan['plan_id']}/wageshield", headers=headers["supervisor"])
    assert wages.status_code == 200, wages.text
    copilot = client.post("/copilot/message", headers=headers["supervisor"], json={
        "message": "Explain this plan metrics.", "context_plan_id": plan["plan_id"]})
    assert copilot.status_code == 200, copilot.text
    assert copilot.json()["mode"] == "deterministic_fallback"
    assert copilot.json()["simulation_only"] is True


def test_identity_profile_contract(demo_env):
    """IMP-025 regression: identity returns actor_id/organization_id/roles[]; 401 unauthenticated."""
    client, _, demo, _ = demo_env
    assert client.get("/identity/profile").status_code == 401
    headers = {"Authorization": "Bearer " + demo["tokens"]["supervisor"]}
    resp = client.get("/identity/profile", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["actor_id"] == "demo-supervisor"
    assert body["organization_id"] == demo["organization_id"]
    assert body["roles"] == ["supervisor"]
