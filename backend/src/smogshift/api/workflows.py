"""Scoped service adapters, immutable request binding and independently checked retrieval."""
import hashlib
import json
from datetime import datetime, timedelta
from uuid import uuid4
from sqlalchemy import select
from smogshift.database.models import (ApiSnapshotBinding, Snapshot, PollutionScenario, Worksite,
    Worker, Task, WorkZone, CandidatePlan, SolverRunBinding, WorkerSlotState, PlanAssignment)
from smogshift.services.snapshots import create_validated_snapshot, require_optimization_ready
from smogshift.solver.contracts import SolveRequest, Candidate
from smogshift.solver.persistence import _verify_source_linkage, load_bound_request
from smogshift.solver.preflight import check_request
from smogshift.solver.validator import validate_candidate
from .security import ApiError, audit, scoped
from .contracts import PlanResponse


def scenario_mapping(session, scenario_set_id):
    return {s.scenario_name:s.scenario_id for s in session.scalars(select(PollutionScenario).where(
        PollutionScenario.scenario_set_id==scenario_set_id)).all()}


def check_scope(session, inputs, actor):
    if inputs.organization_id != actor.organization_id:
        audit(session,actor,"input.scope",outcome="denied");session.commit()
        raise ApiError(403,"organization_mismatch","Input organization must match authenticated organization")
    scoped(session,Worksite,"site_id",inputs.site_id,actor)
    for model,key,ids in ((Worker,"worker_id",[w.worker_id for w in inputs.workers]),
        (Task,"task_id",[t.task_id for t in inputs.tasks]),(WorkZone,"zone_id",[z.zone_id for z in inputs.zones])):
        for value in ids:
            scoped(session,model,key,value,actor)


def create_snapshot(session, actor, request, scenario_set_id, *, parent=None, intervention_id=None):
    inputs,_=request.materialize()
    check_scope(session,inputs,actor)
    check_request(request)
    _verify_source_linkage(session,request,inputs.forecast_reference,scenario_set_id,
                          scenario_mapping(session,scenario_set_id))
    _recheck_execution_prefix(session, request, actor)  # S01: forged caller history rejected at creation too
    snapshot=create_validated_snapshot(session,uuid4().hex,actor.organization_id,inputs.canonical_payload(),commit=False)
    session.add(ApiSnapshotBinding(snapshot_id=snapshot.snapshot_id,organization_id=actor.organization_id,
        request_json=request.model_dump_json(),request_hash=request.fingerprint,scenario_set_id=scenario_set_id,
        parent_snapshot_id=parent,intervention_id=intervention_id,hypothetical=parent is not None))
    audit(session,actor,"snapshot.created",snapshot.snapshot_id,versions={"snapshot":snapshot.content_sha256,"request":request.fingerprint})
    session.flush()
    return snapshot


def _recheck_execution_prefix(session, request, actor):
    """S01: re-verify authoritative reviewed prefix evidence at every consumption."""
    if request.execution_prefix is None:
        return
    from smogshift.services.execution_evidence import load_execution_review
    prefix = request.execution_prefix
    try:
        authoritative = load_execution_review(session, request.model_copy(update={"execution_prefix_json": None}),
            organization_id=actor.organization_id, evidence_id=prefix.execution_evidence_id, current_slot=prefix.current_slot)
    except ValueError as exc:
        raise ApiError(409, "execution_evidence_invalid", f"Reviewed execution evidence rejected: {exc}") from exc
    # S01: exact canonical equality with authoritative reviewed prefix; any tampered field rejects.
    def canonical(value):
        data = value.model_dump(mode="json")
        data["workers"].sort(key=lambda w: w["worker_id"])
        for worker in data["workers"]:
            worker["slots"].sort(key=lambda row: row["slot"])
            for field in ("worked_slots", "outdoor_work_slots", "rest_reset_slots"):
                worker[field].sort()
        return json.dumps(data, sort_keys=True, separators=(",", ":"))
    if canonical(prefix) != canonical(authoritative):
        raise ApiError(409, "execution_evidence_invalid", "Submitted execution prefix differs from authoritative reviewed prefix")


def bound_snapshot(session, snapshot_id, actor):
    snapshot=scoped(session,Snapshot,"snapshot_id",snapshot_id,actor)
    binding=scoped(session,ApiSnapshotBinding,"snapshot_id",snapshot_id,actor)
    inputs=require_optimization_ready(snapshot)
    request=SolveRequest.model_validate_json(binding.request_json)
    if request.fingerprint!=binding.request_hash or inputs.canonical_payload()!=request.materialize()[0].canonical_payload():
        raise ApiError(409,"snapshot_binding_invalid","Snapshot request integrity check failed")
    check_scope(session,inputs,actor)
    _verify_source_linkage(session,request,inputs.forecast_reference,binding.scenario_set_id,
                          scenario_mapping(session,binding.scenario_set_id))
    _recheck_execution_prefix(session, request, actor)
    return snapshot,binding,request


def _evidence_candidate(session, plan, actor):
    binding=scoped(session,SolverRunBinding,"run_id",plan.run_id,actor)
    evidence=json.loads(binding.evidence_json)
    candidate_id=evidence.get("persisted_candidates",{}).get(plan.plan_id)
    matching=[c for c in evidence.get("submitted_candidates",[]) if c["candidate_id"]==candidate_id]
    if len(matching)!=1:
        raise ApiError(409,"candidate_evidence_missing","Candidate has no exact immutable evidence")
    return Candidate.model_validate_json(json.dumps(matching[0]))


def validated_plan(session, plan_id, actor):
    plan=scoped(session,CandidatePlan,"plan_id",plan_id,actor)
    if plan.pareto_status=="stale_invalidated":  # S04: stale plans rejected at revalidation/approval
        raise ApiError(409,"stale_plan","Plan was invalidated as stale and cannot be revalidated or approved")
    binding=scoped(session,SolverRunBinding,"run_id",plan.run_id,actor)
    request=load_bound_request(session,organization_id=actor.organization_id,run_id=plan.run_id)
    _recheck_execution_prefix(session, request, actor)
    evidence=json.loads(binding.evidence_json)
    candidate_id=evidence.get("persisted_candidates",{}).get(plan_id)
    matching=[c for c in evidence.get("submitted_candidates",[]) if c["candidate_id"]==candidate_id]
    if len(matching)!=1:
        raise ApiError(409,"candidate_evidence_missing","Candidate has no exact immutable evidence")
    candidate=Candidate.model_validate_json(json.dumps(matching[0]))
    stored=session.scalars(select(WorkerSlotState).where(WorkerSlotState.organization_id==actor.organization_id,
        WorkerSlotState.plan_id==plan_id).execution_options(populate_existing=True)).all()
    actual={(s.worker_id,s.slot_index):(s.activity_state,s.location_zone_id) for s in stored}
    expected={(s.worker_id,s.slot):(s.state,s.zone_id) for s in candidate.slots}
    if len(stored)!=len(expected) or actual!=expected:
        raise ApiError(409,"candidate_invalid","Persisted schedule differs from immutable candidate evidence")
    inputs,_=request.materialize()
    start=datetime.fromisoformat(inputs.horizon_start)
    expected_assignments={(s.worker_id,start+timedelta(minutes=30*s.slot)):(s.task_id,s.zone_id)
        for s in candidate.slots if s.zone_id is not None}
    assignments=session.scalars(select(PlanAssignment).where(PlanAssignment.organization_id==actor.organization_id,
        PlanAssignment.plan_id==plan_id).execution_options(populate_existing=True)).all()
    actual_assignments={(a.worker_id,datetime.fromisoformat(a.start_at)):(a.task_id,a.zone_id) for a in assignments}
    if len(assignments)!=len(expected_assignments) or actual_assignments!=expected_assignments:
        raise ApiError(409,"candidate_invalid","Persisted assignments differ from immutable candidate evidence")
    report=validate_candidate(request,candidate,expected_target=candidate.target)
    if not report.is_valid or plan.validation_status!="validated_simulation":
        raise ApiError(409,"candidate_invalid","Candidate failed independent validation")
    # Compare persisted transport metrics to independently reconstructed immutable candidate.
    if (plan.target_b_paise,plan.target_u_slots,plan.target_t_score)!=(candidate.target.b_paise,candidate.target.u_slots,candidate.target.t_score):
        raise ApiError(409,"candidate_invalid","Persisted target differs from validated candidate")
    return plan,request,candidate


def plan_response(session, plan_id, actor):
    try:
        plan,_,candidate=validated_plan(session,plan_id,actor)
    except ApiError as exc:
        if exc.code!="stale_plan":
            raise
        # S04: expose stale status truthfully in listings; revalidation/approval still reject above.
        plan=scoped(session,CandidatePlan,"plan_id",plan_id,actor)
        candidate=_evidence_candidate(session,plan,actor)
        return PlanResponse(plan_id=plan.plan_id,run_id=plan.run_id,pareto_status="stale_invalidated",candidate=candidate)
    return PlanResponse(plan_id=plan.plan_id,run_id=plan.run_id,pareto_status=plan.pareto_status,candidate=candidate)
