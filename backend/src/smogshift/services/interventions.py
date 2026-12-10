"""Counterfactual intervention evaluation and cross-target Pareto frontier using B04/IMP-021 interfaces.

Governance & evidence boundaries (V5.0 / IMP-014 / IMP-015 / T02):
- Only V5.0-catalog interventions are permitted; invented exposure reductions reject.
- Verified mode ('verified') requires a persisted DB session for all evidence-dependent interventions;
  optional-session bypass is prohibited.
- Paid suspension and backlog release consume immutable IMP-022 reviewed authorization records.
- Alternative-zone eligibility ('suitable_zone') in verified mode enforces actual regulatory source freshness
  via services.regulatory.is_regulatory_check_fresh (never hardcoded True), verifies persisted RegulatoryReview,
  RegulatoryDocument, RegulatoryRule, and WorkZone, and deterministically evaluates services.eligibility.
- Scenario-specific eligibility (H22 / adverse-scenario restrictions) is NEVER overwritten with a uniform mask:
  new zone eligibility is intersected (logical AND) with each scenario's existing eligibility mask in both
  verified and hypothetical modes.
- Original SolveRequest, OptimizationInput, SolverPolicy, and IMP-021 ExecutionPrefixContract are preserved
  without in-place mutation.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from smogshift.services.intervention_evidence import require_authorization
from smogshift.core.inputs import OptimizationInput
from smogshift.database.models import (
    RegulatoryDocument,
    RegulatoryReview,
    RegulatoryRule,
    Task,
    Worksite,
    WorkZone,
)
from smogshift.services.backlog import SLOT_MINUTES, _require_positive_int, require_releasable_backlog
from smogshift.services.eligibility import evaluate_task_eligibility
from smogshift.services.regulatory import is_regulatory_check_fresh
from smogshift.services.regulatory_review import regulatory_version
from smogshift.solver.contracts import Candidate, SolveRequest, SolverPolicy, Target
from smogshift.solver.cpsat_model import solve_target
from smogshift.solver.pareto import scenario_diagnostics
from smogshift.solver.validator import ValidatedCandidate, validate_candidate

ALLOWED_INTERVENTIONS: set[str] = {
    "shift_window",
    "suitable_zone",
    "genuine_backlog",
    "permissible_deadline",
    "verified_paid_suspension",
}
EVIDENCE_DEPENDENT_INTERVENTIONS: set[str] = {
    "verified_paid_suspension",
    "suitable_zone",
    "genuine_backlog",
}
VALID_EVIDENCE_MODES: set[str] = {"verified", "hypothetical_simulation"}


@dataclass(frozen=True)
class CounterfactualResult:
    intervention_kind: str
    baseline_validated: ValidatedCandidate
    counterfactual_validated: ValidatedCandidate | None
    intervention_cost_paise: int
    backlog_unscheduled_tasks: tuple[str, ...]
    metric_deltas: dict[str, int]
    evidence_mode: Literal["verified", "hypothetical_simulation"] = "verified"
    is_hypothetical: bool = False
    verified_evidence_refs: tuple[str, ...] = ()
    simulation_assumption: str | None = None
    counterfactual_request: SolveRequest | None = None
    recommendation: None = None
    recommendation_reason: str = "No automatic recommendation; human review required"


def _metric_vector(cand: Candidate) -> tuple[int, ...]:
    m = cand.metrics
    return (
        tuple(m[k] for k in ("Z", "M", "F") if k in m)
        + (-m["B"], m["G"], -m["T"], -m["U"], m["S02"], m["S03"], m["S04"], m["S05"])
    )


def _dominates(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
    return all(x <= y for x, y in zip(a, b)) and any(x < y for x, y in zip(a, b))


def _require_non_negative_int(value: Any, *, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer; got {value!r}.")
    return value


def _require_site(session: Session, *, organization_id: str, site_id: str) -> Worksite:
    site = session.scalars(
        select(Worksite).where(
            Worksite.organization_id == organization_id,
            Worksite.site_id == site_id,
        )
    ).one_or_none()
    if site is None:
        raise ValueError(f"Worksite {site_id!r} not found in organization {organization_id!r}.")
    return site


def _horizon_start_in_tz(horizon_start: str, timezone_name: str) -> datetime:
    parsed = datetime.fromisoformat(horizon_start)
    tz = ZoneInfo(timezone_name)
    return parsed.replace(tzinfo=tz) if parsed.tzinfo is None else parsed.astimezone(tz)


def _require_nonnegative_int(value: Any, *, field_name: str, context: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{context} requires explicit non-negative integer {field_name}; got {value!r}.")
    return value


def _validate_worker_entitlements(
    worker_entitlements: dict[str, int] | None,
    *,
    policy: SolverPolicy,
    input_worker_ids: set[str],
    allow_zero: bool = False,
) -> dict[str, int]:
    """Require explicit per-worker integer entitlements; reject blanket allowances."""
    if not isinstance(worker_entitlements, dict) or not worker_entitlements:
        raise ValueError(
            "verified_paid_suspension requires explicit worker_entitlements mapping "
            "(worker_id -> non-negative int paise); blanket allowances are prohibited."
        )
    policy_by_worker = {wp.worker_id: wp for wp in policy.workers}
    validated: dict[str, int] = {}
    checker = _require_nonnegative_int if allow_zero else _require_positive_int
    for wid, amount in worker_entitlements.items():
        if not isinstance(wid, str) or not wid.strip() or wid not in input_worker_ids:
            raise ValueError(f"Unknown worker_id {wid!r} in worker_entitlements.")
        wp = policy_by_worker.get(wid)
        if wp is None or wp.pay.mode != "authorized" or wp.pay.value is None:
            raise ValueError(f"Worker {wid!r} lacks an authorized PayPolicy for paid suspension entitlement.")
        validated[wid] = checker(
            amount,
            field_name="worker_entitlements amount",
            context=f"Worker {wid!r}",
        )
    return validated


def _compute_verified_zone_eligibility(
    session: Session,
    *,
    organization_id: str,
    site_id: str,
    horizon_start: str,
    slot_count: int,
    task_id: str,
    new_zone_id: str,
    expected_zone_type: str,
    regulatory_review_id: str | None,
    reference_now: datetime | None,
) -> tuple[str, list[str], tuple[str, ...]]:
    """Deterministically re-evaluate alternative-zone eligibility with actual regulatory source freshness."""
    if not isinstance(regulatory_review_id, str) or not regulatory_review_id.strip():
        raise ValueError(
            "suitable_zone requires persisted regulatory_review_id in verified mode; "
            "caller-supplied eligibility assertions are not authoritative."
        )

    ref_now = reference_now if reference_now is not None else datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        raise ValueError("reference_now must be timezone-aware.")

    site = _require_site(session, organization_id=organization_id, site_id=site_id)
    db_task = session.scalars(
        select(Task).where(
            Task.organization_id == organization_id,
            Task.site_id == site_id,
            Task.task_id == task_id,
        )
    ).one_or_none()
    if db_task is None:
        raise ValueError(f"Task {task_id!r} not found in organization {organization_id!r} site {site_id!r}.")

    target_zone = session.scalars(
        select(WorkZone).where(
            WorkZone.organization_id == organization_id,
            WorkZone.site_id == site_id,
            WorkZone.zone_id == new_zone_id,
        )
    ).one_or_none()
    if target_zone is None:
        raise ValueError(f"WorkZone {new_zone_id!r} not found in organization {organization_id!r} site {site_id!r}.")
    if target_zone.environment_type != expected_zone_type:
        raise ValueError(
            f"WorkZone {new_zone_id!r} environment_type {target_zone.environment_type!r} "
            f"does not match input zone_type {expected_zone_type!r}."
        )

    review = session.scalars(
        select(RegulatoryReview).where(
            RegulatoryReview.review_id == regulatory_review_id,
            RegulatoryReview.organization_id == organization_id,
            RegulatoryReview.site_id == site_id,
            RegulatoryReview.jurisdiction_id == site.jurisdiction_id,
        )
    ).one_or_none()
    if review is None:
        raise ValueError(
            f"RegulatoryReview {regulatory_review_id!r} not found for organization {organization_id!r}, "
            f"site {site_id!r}, jurisdiction {site.jurisdiction_id!r}."
        )

    current_version = regulatory_version(session, site.jurisdiction_id)
    if review.source_version != current_version:
        raise ValueError(
            f"RegulatoryReview {regulatory_review_id!r} is stale (source_version mismatch with current registry)."
        )

    start_dt = _horizon_start_in_tz(horizon_start, site.timezone)
    end_dt = start_dt + timedelta(minutes=SLOT_MINUTES * slot_count)
    rev_start = _horizon_start_in_tz(review.valid_from, site.timezone)
    rev_end = _horizon_start_in_tz(review.valid_until, site.timezone)
    if start_dt < rev_start or end_dt > rev_end:
        raise ValueError(
            f"RegulatoryReview {regulatory_review_id!r} effective interval "
            f"[{review.valid_from}, {review.valid_until}] does not cover planning horizon."
        )

    payload = json.loads(review.evidence_json)
    document_hashes = payload.get("document_hashes", {})
    rule_outcomes = payload.get("rule_outcomes", {})
    coverage = payload.get("coverage", {})
    if not isinstance(document_hashes, dict) or not document_hashes:
        raise ValueError(f"RegulatoryReview {regulatory_review_id!r} lacks reviewed document_hashes.")

    # Compute actual regulatory freshness from persisted review and document timestamps (never hardcoded True).
    review_fresh = is_regulatory_check_fresh(review.reviewed_at, now=ref_now)
    docs_fresh = True
    for doc_id, expected_hash in document_hashes.items():
        doc = session.get(RegulatoryDocument, doc_id)
        if (
            doc is None
            or doc.verification_status != "verified"
            or doc.jurisdiction_id != site.jurisdiction_id
            or doc.document_hash != expected_hash
        ):
            raise ValueError(
                f"RegulatoryDocument {doc_id!r} referenced by review {regulatory_review_id!r} "
                "is missing, unverified, or mismatched."
            )
        if not is_regulatory_check_fresh(doc.retrieved_at, now=ref_now):
            docs_fresh = False
    regulatory_fresh = review_fresh and docs_fresh

    slot_rule_refs = coverage.get(task_id)
    if not isinstance(slot_rule_refs, list) or len(slot_rule_refs) != slot_count:
        raise ValueError(
            f"RegulatoryReview {regulatory_review_id!r} lacks complete slot coverage for task {task_id!r} "
            f"(expected {slot_count} slots)."
        )

    computed_eligibility: list[str] = []
    for index, refs in enumerate(slot_rule_refs):
        slot_at = start_dt + timedelta(minutes=SLOT_MINUTES * index)
        rules_for_slot: list[dict[str, Any]] = []
        for rule_id in refs:
            rule = session.get(RegulatoryRule, rule_id)
            outcome = rule_outcomes.get(rule_id)
            if rule is None or not isinstance(outcome, dict):
                raise ValueError(
                    f"RegulatoryReview {regulatory_review_id!r} references missing rule/outcome {rule_id!r}."
                )
            rules_for_slot.append(
                dict(
                    rule_id=rule_id,
                    jurisdiction_id=site.jurisdiction_id,
                    task_category=rule.task_category,
                    applicable_zone_types=json.loads(rule.applicable_zone_types),
                    effective_from=rule.effective_from,
                    effective_until=rule.effective_until,
                    effect=rule.effect,
                    verification_status="verified",
                    activation_status=outcome["activation"],
                    conditional_outcome=outcome["conditional"],
                    reviewed_evidence=outcome["evidence"],
                )
            )
        decision = evaluate_task_eligibility(
            task_id=task_id,
            task_category=db_task.task_category,
            zone_type=target_zone.environment_type,
            jurisdiction_id=site.jurisdiction_id,
            at_date=slot_at.isoformat(),
            regulatory_fresh=regulatory_fresh,
            rules=rules_for_slot,
            timezone_name=site.timezone,
        )
        computed_eligibility.append(decision["status"])

    if not regulatory_fresh:
        raise ValueError(
            f"Regulatory source or review {regulatory_review_id!r} is stale; "
            f"fail-closed eligibility={computed_eligibility}."
        )
    return target_zone.environment_type, computed_eligibility, (regulatory_review_id, f"zone:{new_zone_id}")


def _evaluate_verified_suitable_zone(
    session: Session,
    *,
    organization_id: str,
    site_id: str,
    horizon_start: str,
    slot_count: int,
    task_id: str,
    new_zone_id: str,
    expected_zone_type: str,
    regulatory_review_id: str | None,
    caller_zone_eligibility: list[str] | None,
    reference_now: datetime | None,
    first_slot: int = 0,
) -> tuple[str, list[str], tuple[str, ...]]:
    zone_type, computed_eligibility, refs = _compute_verified_zone_eligibility(
        session,
        organization_id=organization_id,
        site_id=site_id,
        horizon_start=horizon_start,
        slot_count=slot_count,
        task_id=task_id,
        new_zone_id=new_zone_id,
        expected_zone_type=expected_zone_type,
        regulatory_review_id=regulatory_review_id,
        reference_now=reference_now,
    )
    if any(status != "eligible" for status in computed_eligibility[first_slot:]):
        raise ValueError(
            f"Zone {new_zone_id!r} is not verified eligible for task {task_id!r} "
            f"under review {regulatory_review_id!r}: {computed_eligibility}."
        )
    if caller_zone_eligibility is not None and list(caller_zone_eligibility) != computed_eligibility:
        raise ValueError(
            "Caller-supplied new_zone_eligibility conflicts with deterministic RegulatoryReview evaluation."
        )
    return zone_type, computed_eligibility, refs


def _intersect_scenario_eligibility(
    cf_policy: SolverPolicy,
    *,
    task_id: str,
    zone_eligibility: list[str],
) -> SolverPolicy:
    """Intersect new zone eligibility with each scenario's existing H22 eligibility mask (never overwrite)."""
    zone_mask = tuple(status == "eligible" for status in zone_eligibility)
    updated_tasks = []
    for tp in cf_policy.tasks:
        if tp.task_id == task_id and tp.scenario_eligibility.mode == "authorized" and tp.scenario_eligibility.value:
            new_map = {}
            for sc_name, prev_mask in tp.scenario_eligibility.value.items():
                if len(prev_mask) != len(zone_mask):
                    raise ValueError(
                        f"Scenario {sc_name!r} eligibility mask length {len(prev_mask)} "
                        f"does not match slot_count {len(zone_mask)}."
                    )
                # Preserve H22 / adverse-scenario restrictions via logical AND (never relax any False slot).
                new_map[sc_name] = tuple(prev and allowed for prev, allowed in zip(prev_mask, zone_mask, strict=True))
            updated_tasks.append(
                tp.model_copy(
                    update={"scenario_eligibility": tp.scenario_eligibility.model_copy(update={"value": new_map})}
                )
            )
        else:
            updated_tasks.append(tp)
    return cf_policy.model_copy(update={"tasks": tuple(updated_tasks)})


def evaluate_counterfactual_intervention(
    request: SolveRequest,
    target: Target,
    *,
    kind: str,
    task_id: str | None = None,
    new_earliest_slot: int | None = None,
    new_end_slot: int | None = None,
    new_zone_id: str | None = None,
    new_zone_eligibility: list[str] | None = None,
    regulatory_review_id: str | None = None,
    backlog_evidence_id: str | None = None,
    suspension_evidence_id: str | None = None,
    worker_entitlements: dict[str, int] | None = None,
    intervention_cost_paise: int = 0,
    session: Session | None = None,
    evidence_mode: Literal["verified", "hypothetical_simulation"] = "verified",
    simulation_assumption: str | None = None,
    reference_now: datetime | None = None,
) -> CounterfactualResult:
    """Evaluate a V5.0-catalog counterfactual intervention without mutating the original SolveRequest."""
    _ = (backlog_evidence_id, suspension_evidence_id)
    if kind not in ALLOWED_INTERVENTIONS:
        raise ValueError(f"Unsupported or invented intervention '{kind}'; only V5.0 catalog allowed.")
    if evidence_mode not in VALID_EVIDENCE_MODES:
        raise ValueError(f"Invalid evidence_mode {evidence_mode!r}; expected one of {sorted(VALID_EVIDENCE_MODES)}.")
    _require_non_negative_int(intervention_cost_paise, field_name="intervention_cost_paise")

    is_hypothetical = evidence_mode == "hypothetical_simulation"
    if is_hypothetical:
        if not isinstance(simulation_assumption, str) or not simulation_assumption.strip():
            raise ValueError("hypothetical_simulation mode requires an explicit non-empty simulation_assumption.")
    else:
        if simulation_assumption is not None:
            raise ValueError("simulation_assumption is only permitted in hypothetical_simulation mode.")
        if kind in EVIDENCE_DEPENDENT_INTERVENTIONS and session is None:
            raise ValueError(
                f"{kind} requires a persisted DB session in verified mode; optional-session bypass is prohibited."
            )

    inputs, policy = request.materialize()
    input_worker_ids = {w.worker_id for w in inputs.workers}
    verified_refs: tuple[str, ...] = ()
    validated_entitlements: dict[str, int] = {}

    suspension_record = None
    if kind == "verified_paid_suspension":
        if not is_hypothetical:
            suspension_record = require_authorization(session, suspension_evidence_id, inputs,
                kinds={"suspension_floor", "suspension_additive"}, now=reference_now)
            authoritative = {suspension_record.worker_id: suspension_record.amount_paise}
            if worker_entitlements is not None and worker_entitlements != authoritative:
                raise ValueError("Caller entitlement conflicts with reviewed amount")
            worker_entitlements = authoritative
            verified_refs = (suspension_record.authorization_id,)
        validated_entitlements = _validate_worker_entitlements(
            worker_entitlements, policy=policy, input_worker_ids=input_worker_ids, allow_zero=not is_hypothetical)

    cf_data = json.loads(request.input_json)
    cf_policy = policy

    if kind == "verified_paid_suspension":
        assumption_tag = (f"HYPOTHETICAL_SIMULATION:{simulation_assumption.strip()}" if is_hypothetical
                          else f"reviewed:{suspension_record.authorization_id}")
        updated_workers = []
        for wp in policy.workers:
            if wp.worker_id in validated_entitlements:
                amt = validated_entitlements[wp.worker_id]
                assert wp.pay.value is not None
                new_pay_val = wp.pay.value.model_copy(
                    update={
                        "additive_allowance_paise": (wp.pay.value.additive_allowance_paise if wp.pay.value.allowance_evidence == assumption_tag
                            else wp.pay.value.additive_allowance_paise + amt),
                        "allowance_evidence": assumption_tag,
                    }
                )
                if suspension_record is not None and suspension_record.kind == "suspension_floor":
                    # H23: a floor replaces a lower owed floor; it is never added a second time.
                    worker = next(w for w in cf_data["workers"] if w["worker_id"] == wp.worker_id)
                    worker["guaranteed_pay_paise"] = max(worker["guaranteed_pay_paise"], amt)
                    new_pay_val = wp.pay.value
                updated_workers.append(wp.model_copy(update={"pay": wp.pay.model_copy(update={"value": new_pay_val})}))
            else:
                updated_workers.append(wp)
        cf_policy = policy.model_copy(update={"workers": tuple(updated_workers)})
    else:
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError(f"{kind} requires an explicit task_id.")
        matched = [t for t in cf_data["tasks"] if t["task_id"] == task_id]
        if not matched:
            raise LookupError(f"Task {task_id!r} not found.")
        t_obj = matched[0]
        if any(e == "prohibited" for e in t_obj["eligibility"]):
            raise ValueError(f"Task {task_id!r} is legally prohibited; intervention cannot override.")

        if kind in {"shift_window", "permissible_deadline"}:
            if new_earliest_slot is None and new_end_slot is None:
                raise ValueError(f"{kind} requires new_earliest_slot and/or new_end_slot.")
            earliest = t_obj["earliest_slot"] if new_earliest_slot is None else _require_non_negative_int(
                new_earliest_slot, field_name="new_earliest_slot"
            )
            end = t_obj["end_slot"] if new_end_slot is None else _require_non_negative_int(
                new_end_slot, field_name="new_end_slot"
            )
            if not (0 <= earliest < end <= inputs.slot_count):
                raise ValueError(
                    f"{kind} window [{earliest}, {end}) is outside planning horizon [0, {inputs.slot_count}]."
                )
            if (end - earliest) * SLOT_MINUTES < t_obj["duration_minutes"]:
                raise ValueError(
                    f"{kind} window [{earliest}, {end}) is shorter than task duration {t_obj['duration_minutes']} min."
                )
            if any(t_obj["eligibility"][s] != "eligible" for s in range(earliest, end)):
                raise ValueError(
                    f"{kind} window [{earliest}, {end}) includes non-eligible regulatory slot(s); cannot override."
                )
            if not is_hypothetical and session is not None:
                db_task = session.scalars(
                    select(Task).where(
                        Task.organization_id == inputs.organization_id,
                        Task.site_id == inputs.site_id,
                        Task.task_id == task_id,
                    )
                ).one_or_none()
                if db_task is None:
                    raise ValueError(
                        f"Task {task_id!r} not found in organization {inputs.organization_id!r} site {inputs.site_id!r}."
                    )
                verified_refs = (f"task:{task_id}",)
            t_obj["earliest_slot"] = earliest
            t_obj["end_slot"] = end

        elif kind == "suitable_zone":
            if not isinstance(new_zone_id, str) or not new_zone_id.strip():
                raise ValueError("suitable_zone requires an explicit new_zone_id.")
            zones_by_id = {z["zone_id"]: z for z in cf_data["zones"]}
            if new_zone_id not in zones_by_id:
                raise ValueError(f"Unknown zone {new_zone_id!r}.")
            if not is_hypothetical:
                assert session is not None
                zone_type, computed_elig, verified_refs = _evaluate_verified_suitable_zone(
                    session,
                    organization_id=inputs.organization_id,
                    site_id=inputs.site_id,
                    horizon_start=inputs.horizon_start,
                    slot_count=inputs.slot_count,
                    task_id=task_id,
                    new_zone_id=new_zone_id,
                    expected_zone_type=zones_by_id[new_zone_id]["zone_type"],
                    regulatory_review_id=regulatory_review_id,
                    caller_zone_eligibility=new_zone_eligibility,
                    reference_now=reference_now,
                )
            else:
                if new_zone_eligibility is None or len(new_zone_eligibility) != inputs.slot_count:
                    raise ValueError(
                        f"suitable_zone in hypothetical_simulation mode requires new_zone_eligibility "
                        f"with {inputs.slot_count} slots."
                    )
                if any(e not in {"eligible", "prohibited", "review"} for e in new_zone_eligibility):
                    raise ValueError("Invalid eligibility status in new_zone_eligibility.")
                if any(e != "eligible" for e in new_zone_eligibility):
                    raise ValueError(f"Zone {new_zone_id!r} is not eligible for task {task_id!r}.")
                zone_type = zones_by_id[new_zone_id]["zone_type"]
                computed_elig = list(new_zone_eligibility)

            t_obj["zone_id"] = new_zone_id
            t_obj["zone_type"] = zone_type
            t_obj["eligibility"] = computed_elig
            cf_policy = _intersect_scenario_eligibility(cf_policy, task_id=task_id, zone_eligibility=computed_elig)

        elif kind == "genuine_backlog":
            if not is_hypothetical:
                release = require_authorization(session, backlog_evidence_id, inputs,
                    kinds={"backlog_release"}, now=reference_now)
                if release.task_id != task_id:
                    raise ValueError("Backlog release references a different task")
                _, computed_elig, refs = _evaluate_verified_suitable_zone(
                    session, organization_id=inputs.organization_id, site_id=inputs.site_id,
                    horizon_start=inputs.horizon_start, slot_count=inputs.slot_count,
                    task_id=task_id, new_zone_id=t_obj["zone_id"], expected_zone_type=t_obj["zone_type"],
                    regulatory_review_id=regulatory_review_id, caller_zone_eligibility=None,
                    reference_now=reference_now)
                t_obj["eligibility"] = computed_elig
                cf_policy = _intersect_scenario_eligibility(cf_policy, task_id=task_id, zone_eligibility=computed_elig)
                remaining = (request.execution_prefix.remaining_demand_slots[task_id] * SLOT_MINUTES
                             if request.execution_prefix else t_obj["duration_minutes"])
                require_releasable_backlog(session,organization_id=inputs.organization_id,task_id=task_id,
                    horizon_start_date=_horizon_start_in_tz(inputs.horizon_start,inputs.timezone).date(),
                    expected_remaining_minutes=remaining)
                verified_refs = (release.authorization_id, *refs)
            if any(e != "eligible" for e in t_obj["eligibility"]):
                raise ValueError(f"Task {task_id!r} is not regulatorily eligible; cannot advance as genuine_backlog.")
            task_policy = next((tp for tp in policy.tasks if tp.task_id == task_id), None)
            if (
                task_policy is not None
                and task_policy.backlog.mode == "authorized"
                and task_policy.backlog.value is not None
                and task_policy.backlog.value.consumed
            ):
                raise ValueError(f"Task {task_id!r} B04 BacklogPolicy is already marked consumed (H36).")
            t_obj["backlog_ready"] = True

    base_cand, _ = solve_target(request, target)
    if base_cand is None:
        raise ValueError("Baseline solve_target produced no candidate for counterfactual comparison.")
    base_rep = validate_candidate(request, base_cand, expected_target=target)
    if not base_rep.is_valid or base_rep.validated is None:
        raise ValueError(f"Baseline candidate failed independent validation: {base_rep.violations}")

    cf_inputs = OptimizationInput.model_validate(cf_data)
    cf_req = SolveRequest.bind(
        cf_inputs,
        cf_policy,
        mode=request.mode,
        seed=request.seed,
        budget=request.budget,
        max_targets=request.max_targets,
    )
    if request.execution_prefix is not None:
        rebound_prefix = request.execution_prefix.model_copy(
            update={"request_fingerprint": cf_req.base_fingerprint}
        )
        cf_req = cf_req.with_execution_prefix(rebound_prefix)

    cf_cand, _ = solve_target(cf_req, target)
    cf_validated: ValidatedCandidate | None = None
    deltas: dict[str, int] = {}
    unscheduled: tuple[str, ...] = ()

    if cf_cand is not None:
        cf_rep = validate_candidate(cf_req, cf_cand, expected_target=target)
        if cf_rep.is_valid and cf_rep.validated is not None:
            cf_validated = cf_rep.validated
            deltas = {
                k: cf_cand.metrics[k] - base_cand.metrics[k]
                for k in ("Z", "M", "B", "G", "T", "U")
                if k in cf_cand.metrics and k in base_cand.metrics
            }
            selected = set(cf_cand.selected_tasks)
            unscheduled = tuple(t.task_id for t in cf_inputs.tasks if t.task_id not in selected)

    return CounterfactualResult(
        counterfactual_request=cf_req,
        intervention_kind=kind,
        baseline_validated=base_rep.validated,
        counterfactual_validated=cf_validated,
        intervention_cost_paise=intervention_cost_paise,
        backlog_unscheduled_tasks=unscheduled,
        metric_deltas=deltas,
        evidence_mode=evidence_mode,
        is_hypothetical=is_hypothetical,
        verified_evidence_refs=verified_refs if not is_hypothetical else (),
        simulation_assumption=simulation_assumption.strip() if is_hypothetical and simulation_assumption else None,
    )


def evaluate_cross_target_frontier(
    request: SolveRequest,
    targets_and_candidates: list[tuple[Target, Candidate | ValidatedCandidate]],
) -> dict[str, Any]:
    """Validate candidates across distinct Target tuples, deduplicate schedules, and return non-dominated Pareto."""
    diag = scenario_diagnostics(request)
    dedup: dict[tuple, tuple[Target, Candidate, ValidatedCandidate]] = {}
    rejected: list[tuple[str, tuple[str, ...]]] = []

    for tgt, supplied in targets_and_candidates:
        cand = (
            Candidate.model_validate_json(supplied.candidate_json)
            if isinstance(supplied, ValidatedCandidate)
            else supplied
        )
        if cand.request_hash != request.fingerprint:
            rejected.append((cand.candidate_id, ("request_hash mismatch",)))
            continue
        rep = validate_candidate(request, cand, expected_target=tgt)
        if not rep.is_valid or rep.validated is None:
            rejected.append((cand.candidate_id, rep.violations))
            continue
        sig = tuple(sorted((s.worker_id, s.slot, s.state, s.zone_id, s.task_id, s.roles) for s in cand.slots))
        if sig not in dedup or cand.candidate_id < dedup[sig][1].candidate_id:
            dedup[sig] = (tgt, cand, rep.validated)

    valid_pairs = list(dedup.values())
    vectors = [_metric_vector(c) for _, c, _ in valid_pairs]
    alternatives: list[ValidatedCandidate] = []
    for i, (_t, _c, val) in enumerate(valid_pairs):
        if not any(_dominates(vectors[j], vectors[i]) for j in range(len(valid_pairs)) if i != j):
            alternatives.append(val)

    return {
        "alternatives": tuple(alternatives),
        "rejected": tuple(rejected),
        "scenario_diagnostics": diag,
        "recommendation": None,
        "recommendation_reason": "No automatic recommendation; human review required",
    }
