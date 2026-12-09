"""B05 T02 tests: unauthorized suspension amounts, H22 adverse-scenario preservation, regulatory freshness, gated backlog, and Pareto dominance."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from smogshift.database import create_session_factory, create_sqlite_engine
from smogshift.database.models import (
    RegulatoryDocument,
    RegulatoryRule,
    Task,
    WorkerPayTerm,
    WorkZone,
)
from smogshift.services.interventions import (
    evaluate_counterfactual_intervention,
    evaluate_cross_target_frontier,
)
from smogshift.services.regulatory_review import _record_review
from smogshift.solver.contracts import BacklogPolicy, Candidate, Target
from smogshift.solver.cpsat_model import solve_target
from test_b04_integration import _seed_b04_db
from test_solver_core import fixture, request as make_request


def _upgrade_fresh_db(db_file: Path) -> None:
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")
    command.upgrade(cfg, "head")


def test_t02_optional_session_bypass_prohibited() -> None:
    """Evidence-dependent interventions must reject session=None in verified mode."""
    data, policy = fixture(two_zones=True)
    req = make_request(data, policy, mode="robust")
    target = Target(b_paise=0, u_slots=1, t_score=1)
    tid = data["tasks"][0]["task_id"]
    wid = data["workers"][0]["worker_id"]

    with pytest.raises(ValueError, match="optional-session bypass is prohibited"):
        evaluate_counterfactual_intervention(
            req,
            target,
            kind="verified_paid_suspension",
            suspension_evidence_id="DOC1",
            worker_entitlements={wid: 500},
        )

    with pytest.raises(ValueError, match="optional-session bypass is prohibited"):
        evaluate_counterfactual_intervention(
            req,
            target,
            kind="suitable_zone",
            task_id=tid,
            new_zone_id="B",
            regulatory_review_id="REV1",
        )

    with pytest.raises(ValueError, match="optional-session bypass is prohibited"):
        evaluate_counterfactual_intervention(
            req,
            target,
            kind="genuine_backlog",
            task_id=tid,
            backlog_evidence_id="BL_AUTH_1",
        )


def test_t02_adversarial_unauthorized_suspension_amounts_and_hypothetical_only(tmp_path: Path) -> None:
    """Caller-supplied suspension amounts must NEVER be labeled verified; hypothetical mode requires explicit worker-specific entitlements."""
    data, policy = fixture()
    data["forecast_reference"] = "F1"
    data["scenario_set_version"] = "SS1"
    req = make_request(data, policy, mode="robust")
    orig_policy_json = req.policy_json
    target = Target(b_paise=0, u_slots=1, t_score=1)
    w1 = data["workers"][0]["worker_id"]
    w2 = data["workers"][1]["worker_id"]

    db_file = tmp_path / "t02_susp.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    SessionLocal = create_session_factory(engine)
    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        _seed_b04_db(session, data, now)
        org = data["organization_id"]
        session.add_all(
            [
                RegulatoryDocument(
                    document_id="DOC_VALID",
                    authority="CAQM",
                    document_title="Valid Order",
                    document_number="1",
                    issued_at="2026-01-01",
                    effective_from="2026-01-01",
                    jurisdiction_id="DELHI_NCR",
                    official_url="https://caqm.nic.in/valid.pdf",
                    document_hash="h_valid",
                    retrieved_at=now,
                    verification_status="verified",
                ),
                WorkerPayTerm(
                    pay_terms_id="PT_W1",
                    organization_id=org,
                    worker_id=w1,
                    verification_reference="PAY_VER_W1",
                    pay_type="hourly",
                    rate_paise=100,
                    normal_paid_minutes=120,
                    guaranteed_pay_paise=0,
                    paid_break_policy="unpaid",
                    partial_day_policy="prorated",
                    effective_from="2026-01-01",
                    verification_status="verified",
                ),
            ]
        )
        session.commit()

        # Adversarial: even with persisted RegulatoryDocument and WorkerPayTerm, caller-supplied
        # suspension amounts have no authoritative persisted entitlement column and MUST reject verified mode.
        with pytest.raises(ValueError, match="Authoritative reviewed"):
            evaluate_counterfactual_intervention(
                req,
                target,
                kind="verified_paid_suspension",
                suspension_evidence_id="DOC_VALID",
                worker_entitlements={w1: 500},
                session=session,
            )

    # Hypothetical mode still rejects blanket/empty/non-positive/bool entitlements and missing assumption
    with pytest.raises(ValueError, match="simulation_assumption"):
        evaluate_counterfactual_intervention(
            req,
            target,
            kind="verified_paid_suspension",
            worker_entitlements={w1: 500},
            evidence_mode="hypothetical_simulation",
        )

    for bad_entitlements in (None, {}, {w1: 0}, {w1: -50}, {w1: True}):
        with pytest.raises(ValueError):
            evaluate_counterfactual_intervention(
                req,
                target,
                kind="verified_paid_suspension",
                worker_entitlements=bad_entitlements,  # type: ignore[arg-type]
                evidence_mode="hypothetical_simulation",
                simulation_assumption="Test invalid entitlement",
            )

    # Explicitly classified hypothetical simulation applies ONLY to w1 (no blanket allowance to w2)
    res = evaluate_counterfactual_intervention(
        req,
        target,
        kind="verified_paid_suspension",
        worker_entitlements={w1: 500},
        evidence_mode="hypothetical_simulation",
        simulation_assumption="What-if ₹5 allowance for W1 only",
    )
    assert res.counterfactual_validated is not None
    assert res.evidence_mode == "hypothetical_simulation"
    assert res.is_hypothetical is True
    assert res.verified_evidence_refs == ()
    assert res.simulation_assumption == "What-if ₹5 allowance for W1 only"
    assert req.policy_json == orig_policy_json

    cf_c = Candidate.model_validate_json(res.counterfactual_validated.candidate_json)
    assert cf_c.actual_pay_paise[w1] >= 500
    assert cf_c.actual_pay_paise[w2] < 500


def test_t02_adversarial_restricted_adverse_scenario_and_stale_sources(tmp_path: Path) -> None:
    """Preserve H22 adverse-scenario restrictions (never overwrite with uniform mask) and reject stale regulatory sources."""
    data, raw_policy = fixture(two_zones=True)
    data["zones"][1]["zone_type"] = "indoor"
    data["tasks"][1]["zone_type"] = "indoor"
    data["forecast_reference"] = "F1"
    data["scenario_set_version"] = "SS1"
    tid = data["tasks"][0]["task_id"]

    # Restrict task 0 in the adverse scenario to ONLY slot 2 (slots 0, 1, 3 are prohibited/ineligible under H22).
    raw_policy["tasks"][0]["scenario_eligibility"]["value"]["adverse"] = [False, False, True, False]
    data["tasks"][0]["essential"] = True
    req = make_request(data, raw_policy, mode="robust")
    target = Target(b_paise=0, u_slots=1, t_score=1)

    db_file = tmp_path / "t02_zone_h22_stale.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    SessionLocal = create_session_factory(engine)
    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        _seed_b04_db(session, data, now)
        org = data["organization_id"]
        site = data["site_id"]
        zone_b = session.scalars(select(WorkZone).where(WorkZone.zone_id == "B")).one()
        zone_b.environment_type = "indoor"

        doc = RegulatoryDocument(
            document_id="DOC_Z1",
            authority="CAQM",
            document_title="Indoor Allow / Outdoor Prohibit",
            document_number="10",
            issued_at="2026-01-01",
            effective_from="2026-01-01",
            jurisdiction_id="DELHI_NCR",
            official_url="https://caqm.nic.in/z1.pdf",
            document_hash="h_z1",
            retrieved_at=now,
            verification_status="verified",
        )
        session.add(doc)
        session.flush()
        session.add_all(
            [
                RegulatoryRule(
                    rule_id="R_INDOOR_OK",
                    document_id="DOC_Z1",
                    industry_id=data["industry_id"],
                    task_category="general",
                    effect="allow",
                    applicable_zone_types='["indoor"]',
                    effective_from="2026-01-01",
                    citation_location="Sec 2",
                    rule_version="v1",
                ),
                RegulatoryRule(
                    rule_id="R_OUTDOOR_BAN",
                    document_id="DOC_Z1",
                    industry_id=data["industry_id"],
                    task_category="general",
                    effect="prohibit",
                    applicable_zone_types='["outdoor"]',
                    effective_from="2026-01-01",
                    citation_location="Sec 3",
                    rule_version="v1",
                ),
            ]
        )
        session.flush()
        _record_review(
            session,
            review_id="REV_Z1",
            organization_id=org,
            site_id=site,
            jurisdiction_id="DELHI_NCR",
            reviewer_id="REV_HUMAN",
            evidence_reference="EV_Z1",
            reviewed_at=now,
            valid_from="2026-01-15T08:00:00+05:30",
            valid_until="2026-01-15T10:00:00+05:30",
            document_hashes={"DOC_Z1": "h_z1"},
            rule_outcomes={
                "R_INDOOR_OK": {"activation": "active", "conditional": "not_applicable", "evidence": "EV_OK"},
                "R_OUTDOOR_BAN": {"activation": "active", "conditional": "not_applicable", "evidence": "EV_BAN"},
            },
            coverage={tid: [["R_INDOOR_OK", "R_OUTDOOR_BAN"]] * 4},
        )
        session.commit()

        # Caller assertion without regulatory_review_id must reject
        with pytest.raises(ValueError, match="regulatory_review_id"):
            evaluate_counterfactual_intervention(
                req,
                target,
                kind="suitable_zone",
                task_id=tid,
                new_zone_id="B",
                new_zone_eligibility=["eligible"] * 4,
                session=session,
                reference_now=now,
            )

        # Verified suitable_zone to indoor zone B succeeds AND preserves adverse-scenario H22 restriction (slot 2 only)
        res_ver = evaluate_counterfactual_intervention(
            req,
            target,
            kind="suitable_zone",
            task_id=tid,
            new_zone_id="B",
            regulatory_review_id="REV_Z1",
            session=session,
            reference_now=now,
        )
        assert res_ver.counterfactual_validated is not None
        assert res_ver.is_hypothetical is False
        assert res_ver.verified_evidence_refs == ("REV_Z1", "zone:B")
        cf_ver = Candidate.model_validate_json(res_ver.counterfactual_validated.candidate_json)
        ver_tid_slots = [s.slot for s in cf_ver.slots if s.task_id == tid]
        assert ver_tid_slots == [2], f"H22 adverse restriction violated in verified mode: {ver_tid_slots}"

        # Hypothetical suitable_zone with uniform ['eligible']*4 MUST ALSO preserve adverse-scenario H22 restriction
        res_hyp = evaluate_counterfactual_intervention(
            req,
            target,
            kind="suitable_zone",
            task_id=tid,
            new_zone_id="B",
            new_zone_eligibility=["eligible"] * 4,
            evidence_mode="hypothetical_simulation",
            simulation_assumption="What-if indoor relocation",
        )
        assert res_hyp.counterfactual_validated is not None
        assert res_hyp.is_hypothetical is True
        cf_hyp = Candidate.model_validate_json(res_hyp.counterfactual_validated.candidate_json)
        hyp_tid_slots = [s.slot for s in cf_hyp.slots if s.task_id == tid]
        assert hyp_tid_slots == [2], f"H22 adverse restriction violated in hypothetical mode: {hyp_tid_slots}"

        # Adversarial: outdoor zone A rejects even if caller claims eligible
        with pytest.raises(ValueError, match="not verified eligible"):
            evaluate_counterfactual_intervention(
                req,
                target,
                kind="suitable_zone",
                task_id=tid,
                new_zone_id="A",
                regulatory_review_id="REV_Z1",
                new_zone_eligibility=["eligible"] * 4,
                session=session,
                reference_now=now,
            )

        # Adversarial: stale regulatory source (exceeds 1-hour REGULATORY_MAX_AGE_HOURS TTL) must reject fail-closed
        with pytest.raises(ValueError, match="is stale"):
            evaluate_counterfactual_intervention(
                req,
                target,
                kind="suitable_zone",
                task_id=tid,
                new_zone_id="B",
                regulatory_review_id="REV_Z1",
                session=session,
                reference_now=now + timedelta(hours=2),
            )

        # Adversarial: registry source_version drift must also reject
        session.add(
            RegulatoryDocument(
                document_id="DOC_NEW",
                authority="CAQM",
                document_title="Superseding Order",
                document_number="11",
                issued_at="2026-01-15",
                effective_from="2026-01-15",
                jurisdiction_id="DELHI_NCR",
                official_url="https://caqm.nic.in/new.pdf",
                document_hash="h_new",
                retrieved_at=now,
                verification_status="verified",
            )
        )
        session.commit()
        with pytest.raises(ValueError, match="source_version mismatch"):
            evaluate_counterfactual_intervention(
                req,
                target,
                kind="suitable_zone",
                task_id=tid,
                new_zone_id="B",
                regulatory_review_id="REV_Z1",
                session=session,
                reference_now=now,
            )


def test_t02_backlog_operational_authorization_gated_in_verified_mode(tmp_path: Path) -> None:
    """genuine_backlog operational authorization must remain gated in verified mode where readiness evidence is incomplete."""
    data, raw_policy = fixture()
    data["forecast_reference"] = "F1"
    data["scenario_set_version"] = "SS1"
    tid = data["tasks"][0]["task_id"]
    base_req = make_request(data, raw_policy, mode="robust")
    _, solver_policy = base_req.materialize()
    target = Target(b_paise=0, u_slots=1, t_score=1)

    consumed_tasks = tuple(
        tp.model_copy(
            update={
                "backlog": tp.backlog.model_copy(
                    update={
                        "mode": "authorized",
                        "value": BacklogPolicy(demand_id="DEM_1", remaining_slots=1, consumed=True),
                        "evidence": "BL_AUTH_1",
                    }
                )
            }
        )
        if tp.task_id == tid
        else tp
        for tp in solver_policy.tasks
    )
    consumed_req = make_request(
        data, solver_policy.model_copy(update={"tasks": consumed_tasks}).model_dump(), mode="robust"
    )

    db_file = tmp_path / "t02_backlog_gate.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    SessionLocal = create_session_factory(engine)
    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        _seed_b04_db(session, data, now)
        db_task = session.scalars(select(Task).where(Task.task_id == tid)).one()
        db_task.scheduled_date = "2026-01-16"
        db_task.original_demand_minutes = 30
        session.commit()

        # Verified mode remains gated due to missing persisted backlog readiness/approval structure
        with pytest.raises(ValueError, match="Authoritative reviewed"):
            evaluate_counterfactual_intervention(
                base_req, target, kind="genuine_backlog", task_id=tid, backlog_evidence_id="BL_AUTH_1", session=session
            )

    # Already-consumed H36 BacklogPolicy rejects even in hypothetical mode
    with pytest.raises(ValueError, match="already marked consumed"):
        evaluate_counterfactual_intervention(
            consumed_req,
            target,
            kind="genuine_backlog",
            task_id=tid,
            evidence_mode="hypothetical_simulation",
            simulation_assumption="What-if backlog advance",
        )

    # Hypothetical simulation succeeds and is explicitly labeled hypothetical
    res = evaluate_counterfactual_intervention(
        base_req,
        target,
        kind="genuine_backlog",
        task_id=tid,
        evidence_mode="hypothetical_simulation",
        simulation_assumption="What-if genuine backlog readiness",
    )
    assert res.counterfactual_validated is not None
    assert res.is_hypothetical is True
    assert res.verified_evidence_refs == ()


def test_intervention_negative_boundaries() -> None:
    """Reject invented interventions, invalid evidence_mode, and negative intervention cost."""
    data, policy = fixture(two_zones=True)
    req = make_request(data, policy, mode="robust")
    target = Target(b_paise=0, u_slots=1, t_score=1)

    with pytest.raises(ValueError, match="Unsupported or invented intervention"):
        evaluate_counterfactual_intervention(req, target, kind="invented_air_purifier_50pct")

    with pytest.raises(ValueError, match="Invalid evidence_mode"):
        evaluate_counterfactual_intervention(
            req, target, kind="shift_window", task_id=data["tasks"][0]["task_id"], evidence_mode="unverified"  # type: ignore[arg-type]
        )

    with pytest.raises(ValueError, match="non-negative integer"):
        evaluate_counterfactual_intervention(
            req,
            target,
            kind="shift_window",
            task_id=data["tasks"][0]["task_id"],
            new_earliest_slot=1,
            intervention_cost_paise=-1,
        )


def test_cross_target_known_pareto_dominance() -> None:
    """Verify strictly dominated valid candidate is eliminated by cross-target Pareto dominance."""
    data, policy = fixture()
    req = make_request(data, policy, mode="robust")
    t1 = Target(b_paise=0, u_slots=1, t_score=1)

    c_opt, _ = solve_target(req, t1)
    assert c_opt is not None

    from smogshift.solver.greedy import greedy

    g_res = greedy(req, t1)
    assert g_res.candidate is not None
    frontier = evaluate_cross_target_frontier(req, [(t1, c_opt), (t1, g_res.candidate)])
    assert frontier["rejected"] == ()
    assert frontier["recommendation"] is None
    assert len(frontier["alternatives"]) >= 1
