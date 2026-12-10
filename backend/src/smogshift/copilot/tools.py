"""Authenticated, org-scoped, RBAC-enforced server-side copilot tool dispatcher.

Reuses accepted B06 interfaces (`api.security`, `api.workflows`, `api.jobs`,
`database.repository`) without modifying them. Enforces:
- Exact 5-tool allowlist (V5.0 Section 53, SECURITY.md Section 7).
- Organization isolation via `scoped()` and `validated_plan()` / `bound_snapshot()`.
- Role checks (`supervisor` required for side-effecting job submission).
- Explicit request-level human confirmation for `request_optimization` and
  `evaluate_intervention` (model arguments alone cannot authorize side effects).
- Worker privacy / data minimization (no worker display_name or health notes
  are ever included in tool payloads sent to Gemini).
"""

from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from smogshift.api.jobs import enqueue
from smogshift.api.security import ApiError, Principal, audit, scoped
from smogshift.api.workflows import bound_snapshot, validated_plan
from smogshift.database.models import (
    ApiJob,
    CandidatePlan,
    OptimizationRun,
    Task,
    TaskEligibilityDecision,
)
from smogshift.database.repository import OrganizationRepository

from .contracts import (
    ALLOWLISTED_TOOLS,
    CompareCandidatePlansArgs,
    ConfirmedAction,
    ConfirmedInterventionAction,
    ConfirmedOptimizationAction,
    CopilotCitation,
    EvaluateInterventionArgs,
    ExplainExcludedTaskArgs,
    GetPlanMetricsArgs,
    RequestOptimizationArgs,
)

READ_ROLES: frozenset[str] = frozenset({"supervisor", "reviewer", "approver"})
SUPERVISOR_ROLES: frozenset[str] = frozenset({"supervisor"})


class CopilotToolError(Exception):
    """Structured denial or validation error from a server-side copilot tool."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ToolDispatchOutcome:
    """Verified tool result, provenance citations, and warnings for grounding."""

    tool_name: str
    payload: dict[str, Any]
    citations: tuple[CopilotCitation, ...]
    warnings: tuple[str, ...]
    summary: str


class CopilotToolDispatcher:
    """Executes only the five V5.0 allowlisted tools under the authenticated Principal."""

    def dispatch(
        self,
        session: Session,
        actor: Principal,
        tool_name: str,
        raw_args: dict[str, Any],
        *,
        confirmed_action: ConfirmedAction | None = None,
    ) -> ToolDispatchOutcome:
        if tool_name not in ALLOWLISTED_TOOLS:
            audit(session, actor, "copilot.tool_denied", tool_name, outcome="denied")
            session.commit()
            raise CopilotToolError(
                403,
                "tool_not_allowlisted",
                f"Tool '{tool_name}' is not in the approved SmogShift copilot allowlist.",
            )

        try:
            if tool_name == "get_plan_metrics":
                args = GetPlanMetricsArgs.model_validate(raw_args)
                return self._get_plan_metrics(session, actor, args)
            if tool_name == "explain_excluded_task":
                args = ExplainExcludedTaskArgs.model_validate(raw_args)
                return self._explain_excluded_task(session, actor, args)
            if tool_name == "compare_candidate_plans":
                args = CompareCandidatePlansArgs.model_validate(raw_args)
                return self._compare_candidate_plans(session, actor, args)
            if tool_name == "request_optimization":
                args = RequestOptimizationArgs.model_validate(raw_args)
                return self._request_optimization(session, actor, args, confirmed_action=confirmed_action)
            if tool_name == "evaluate_intervention":
                args = EvaluateInterventionArgs.model_validate(raw_args)
                return self._evaluate_intervention(session, actor, args, confirmed_action=confirmed_action)
        except ValidationError:
            audit(session, actor, "copilot.tool_invalid_args", tool_name, outcome="denied")
            session.commit()
            raise CopilotToolError(
                422,
                "invalid_tool_arguments",
                f"Arguments for tool '{tool_name}' failed strict schema validation.",
            ) from None
        except ApiError as exc:
            raise CopilotToolError(exc.status, exc.code, exc.message) from None

        raise CopilotToolError(403, "tool_not_allowlisted", f"Unsupported tool '{tool_name}'.")

    def _require_role(self, session: Session, actor: Principal, allowed: frozenset[str], tool_name: str) -> None:
        if not actor.roles.intersection(allowed):
            audit(session, actor, "copilot.authorization", tool_name, outcome="denied")
            session.commit()
            raise CopilotToolError(
                403,
                "forbidden",
                f"Authenticated role is not authorized to execute '{tool_name}'.",
            )

    def _get_plan_metrics(
        self,
        session: Session,
        actor: Principal,
        args: GetPlanMetricsArgs,
    ) -> ToolDispatchOutcome:
        self._require_role(session, actor, READ_ROLES, "get_plan_metrics")
        plan, request, candidate = validated_plan(session, args.plan_id, actor)
        inputs, _ = request.materialize()
        ratios = OrganizationRepository(session, actor.organization_id).plan_pay_ratios(plan.plan_id)

        warnings: list[str] = []
        if plan.pareto_status == "stale_invalidated":
            warnings.append(
                f"Plan '{plan.plan_id}' is marked stale_invalidated due to changed regulatory inputs "
                "and requires fresh review and re-optimization."
            )

        selected_tasks = sorted(candidate.selected_tasks)
        excluded_tasks = sorted(t.task_id for t in inputs.tasks if t.task_id not in set(selected_tasks))
        payload: dict[str, Any] = {
            "plan_id": plan.plan_id,
            "run_id": plan.run_id,
            "validation_status": plan.validation_status,
            "pareto_status": plan.pareto_status,
            "simulation_only": True,
            "approval_eligible": False,
            "request_hash": request.fingerprint,
            "target": {
                "b_paise": candidate.target.b_paise,
                "u_slots": candidate.target.u_slots,
                "t_score": candidate.target.t_score,
            },
            "metrics": dict(candidate.metrics),
            "wageshield_ratios": {
                "bpr_pct": ratios.get("bpr_pct"),
                "wpr_pct": ratios.get("wpr_pct"),
                "projected_only": True,
            },
            "task_coverage": {
                "total_tasks": len(inputs.tasks),
                "selected_count": len(selected_tasks),
                "excluded_count": len(excluded_tasks),
                "selected_task_ids": selected_tasks,
                "excluded_task_ids": excluded_tasks,
            },
            "worker_count": len(inputs.workers),
            "stale_invalidated": plan.pareto_status == "stale_invalidated",
        }
        citation = CopilotCitation(
            source_type="candidate_plan",
            source_id=plan.plan_id,
            version_or_hash=request.fingerprint,
            detail=(
                f"Validated simulation plan for run '{plan.run_id}' "
                f"(pareto_status={plan.pareto_status}, validation_status={plan.validation_status})."
            ),
        )
        audit(
            session,
            actor,
            "copilot.tool_executed",
            plan.plan_id,
            outcome="accepted",
            versions={"tool": "get_plan_metrics", "request": request.fingerprint},
        )
        session.commit()
        return ToolDispatchOutcome(
            tool_name="get_plan_metrics",
            payload=payload,
            citations=(citation,),
            warnings=tuple(warnings),
            summary=f"Retrieved verified metrics for plan '{plan.plan_id}'.",
        )

    def _explain_excluded_task(
        self,
        session: Session,
        actor: Principal,
        args: ExplainExcludedTaskArgs,
    ) -> ToolDispatchOutcome:
        self._require_role(session, actor, READ_ROLES, "explain_excluded_task")
        task = scoped(session, Task, "task_id", args.task_id, actor)

        decisions = session.scalars(
            select(TaskEligibilityDecision)
            .where(
                TaskEligibilityDecision.organization_id == actor.organization_id,
                TaskEligibilityDecision.task_id == task.task_id,
            )
            .order_by(TaskEligibilityDecision.slot_interval, TaskEligibilityDecision.decision_id)
        ).all()

        reasons: list[str] = []
        citations: list[CopilotCitation] = []
        warnings: list[str] = []
        permissible_alternatives: list[str] = []

        prohibited_slots = [d for d in decisions if d.status == "prohibited"]
        review_slots = [d for d in decisions if d.status == "review"]
        if prohibited_slots:
            reasons.append(
                f"Regulatory eligibility prohibits execution in {len(prohibited_slots)} slot interval(s)."
            )
            permissible_alternatives.extend(["suitable_zone", "verified_paid_suspension"])
        if review_slots:
            reasons.append(
                f"Regulatory eligibility requires human review in {len(review_slots)} slot interval(s)."
            )
            permissible_alternatives.append("suitable_zone")

        for decision in decisions[:10]:
            citations.append(
                CopilotCitation(
                    source_type="task_eligibility",
                    source_id=decision.decision_id,
                    version_or_hash=decision.regulatory_snapshot_ref,
                    detail=f"slot={decision.slot_interval} status={decision.status}: {decision.reason}",
                )
            )

        plan_status_detail: dict[str, Any] | None = None
        if args.plan_id is not None:
            plan, request, candidate = validated_plan(session, args.plan_id, actor)
            inputs, _ = request.materialize()
            if plan.pareto_status == "stale_invalidated":
                warnings.append(
                    f"Referenced plan '{plan.plan_id}' is stale_invalidated; verify updated regulations."
                )
            matched_inputs = [t for t in inputs.tasks if t.task_id == task.task_id]
            in_plan = task.task_id in set(candidate.selected_tasks)
            snapshot_prohibited = (
                sum(1 for e in matched_inputs[0].eligibility if e == "prohibited") if matched_inputs else 0
            )
            snapshot_review = (
                sum(1 for e in matched_inputs[0].eligibility if e == "review") if matched_inputs else 0
            )
            if in_plan:
                reasons.append(f"Task '{task.task_id}' is scheduled (not excluded) in plan '{plan.plan_id}'.")
            else:
                if snapshot_prohibited:
                    reasons.append(
                        f"Pinned snapshot marks {snapshot_prohibited} slot(s) as regulatorily prohibited (H01)."
                    )
                if snapshot_review:
                    reasons.append(
                        f"Pinned snapshot marks {snapshot_review} slot(s) as pending regulatory review (H01)."
                    )
                if not snapshot_prohibited and not snapshot_review:
                    reasons.append(
                        "Task was not selected in this candidate schedule due to binding workforce, "
                        "window, exposure, or target constraints (no constraint may be overridden)."
                    )
                    permissible_alternatives.extend(["shift_window", "permissible_deadline", "genuine_backlog"])
            plan_status_detail = {
                "plan_id": plan.plan_id,
                "scheduled_in_plan": in_plan,
                "snapshot_prohibited_slots": snapshot_prohibited,
                "snapshot_review_slots": snapshot_review,
                "request_hash": request.fingerprint,
            }
            citations.append(
                CopilotCitation(
                    source_type="candidate_plan",
                    source_id=plan.plan_id,
                    version_or_hash=request.fingerprint,
                    detail=f"Checked task '{task.task_id}' against validated simulation plan '{plan.plan_id}'.",
                )
            )

        if not reasons:
            reasons.append(
                "No persisted TaskEligibilityDecision prohibition found; supply a plan_id to inspect "
                "schedule-specific exclusion under pinned snapshot constraints."
            )

        # Deduplicate while preserving deterministic order.
        unique_alternatives = list(dict.fromkeys(permissible_alternatives))
        payload: dict[str, Any] = {
            "task_id": task.task_id,
            "task_category": task.task_category,
            "site_id": task.site_id,
            "zone_id": task.zone_id,
            "duration_minutes": task.duration_minutes,
            "required_workers": task.required_workers,
            "task_status": task.status,
            "exclusion_reasons": reasons,
            "permissible_catalog_interventions": unique_alternatives,
            "override_permitted": False,
            "plan_context": plan_status_detail,
            "eligibility_decisions_checked": len(decisions),
        }
        audit(
            session,
            actor,
            "copilot.tool_executed",
            task.task_id,
            outcome="accepted",
            versions={"tool": "explain_excluded_task", "plan": args.plan_id},
        )
        session.commit()
        return ToolDispatchOutcome(
            tool_name="explain_excluded_task",
            payload=payload,
            citations=tuple(citations),
            warnings=tuple(warnings),
            summary=f"Retrieved deterministic exclusion analysis for task '{task.task_id}'.",
        )

    def _compare_candidate_plans(
        self,
        session: Session,
        actor: Principal,
        args: CompareCandidatePlansArgs,
    ) -> ToolDispatchOutcome:
        self._require_role(session, actor, READ_ROLES, "compare_candidate_plans")

        # Resolve via scoped ApiJob first (B06 job_id == run_id), falling back to scoped OptimizationRun.
        job = session.scalars(
            select(ApiJob).where(
                ApiJob.job_id == args.run_id,
                ApiJob.organization_id == actor.organization_id,
            )
        ).one_or_none()
        resolved_run_id = job.result_run_id if job is not None else None
        if resolved_run_id is None:
            run = scoped(session, OptimizationRun, "run_id", args.run_id, actor)
            resolved_run_id = run.run_id

        plan_ids = session.scalars(
            select(CandidatePlan.plan_id)
            .where(
                CandidatePlan.organization_id == actor.organization_id,
                CandidatePlan.run_id == resolved_run_id,
                CandidatePlan.validation_status == "validated_simulation",
            )
            .order_by(CandidatePlan.plan_id)
        ).all()

        comparisons: list[dict[str, Any]] = []
        citations: list[CopilotCitation] = []
        warnings: list[str] = []
        repo = OrganizationRepository(session, actor.organization_id)

        for plan_id in plan_ids:
            plan, request, candidate = validated_plan(session, plan_id, actor)
            ratios = repo.plan_pay_ratios(plan_id)
            if plan.pareto_status == "stale_invalidated":
                warnings.append(f"Plan '{plan_id}' is stale_invalidated.")
            comparisons.append(
                {
                    "plan_id": plan.plan_id,
                    "pareto_status": plan.pareto_status,
                    "validation_status": plan.validation_status,
                    "approval_eligible": False,
                    "target": {
                        "b_paise": candidate.target.b_paise,
                        "u_slots": candidate.target.u_slots,
                        "t_score": candidate.target.t_score,
                    },
                    "metrics": dict(candidate.metrics),
                    "bpr_pct": ratios.get("bpr_pct"),
                    "wpr_pct": ratios.get("wpr_pct"),
                }
            )
            citations.append(
                CopilotCitation(
                    source_type="candidate_plan",
                    source_id=plan.plan_id,
                    version_or_hash=request.fingerprint,
                    detail=f"Validated simulation alternative in run '{resolved_run_id}'.",
                )
            )

        payload: dict[str, Any] = {
            "run_id": resolved_run_id,
            "validated_plan_count": len(comparisons),
            "plans": comparisons,
            "recommendation": None,
            "recommendation_policy": "No automatic recommendation; human review required (IMP-011).",
            "simulation_only": True,
        }
        audit(
            session,
            actor,
            "copilot.tool_executed",
            resolved_run_id,
            outcome="accepted",
            versions={"tool": "compare_candidate_plans", "count": len(comparisons)},
        )
        session.commit()
        return ToolDispatchOutcome(
            tool_name="compare_candidate_plans",
            payload=payload,
            citations=tuple(citations),
            warnings=tuple(warnings),
            summary=f"Compared {len(comparisons)} validated candidate plan(s) for run '{resolved_run_id}'.",
        )

    def _request_optimization(
        self,
        session: Session,
        actor: Principal,
        args: RequestOptimizationArgs,
        *,
        confirmed_action: ConfirmedAction | None,
    ) -> ToolDispatchOutcome:
        self._require_role(session, actor, SUPERVISOR_ROLES, "request_optimization")
        if (
            not isinstance(confirmed_action, ConfirmedOptimizationAction)
            or confirmed_action.snapshot_id != args.snapshot_id
            or not confirmed_action.confirmed
        ):
            audit(session, actor, "copilot.confirmation_required", args.snapshot_id, outcome="denied")
            session.commit()
            raise CopilotToolError(
                409,
                "confirmation_required",
                "Optimization submission requires explicit supervisor confirmation and an Idempotency-Key.",
            )

        _, binding, request = bound_snapshot(session, args.snapshot_id, actor)
        if binding.hypothetical:
            raise CopilotToolError(
                409,
                "hypothetical_snapshot",
                "Hypothetical snapshots cannot enter the normal planning workflow.",
            )
        job = enqueue(
            session,
            actor,
            "optimization",
            {"snapshot_id": args.snapshot_id},
            confirmed_action.idempotency_key,
            args.snapshot_id,
        )
        citation = CopilotCitation(
            source_type="api_job",
            source_id=job.job_id,
            version_or_hash=request.fingerprint,
            detail=f"Enqueued durable optimization job for snapshot '{args.snapshot_id}' (status={job.status}).",
        )
        return ToolDispatchOutcome(
            tool_name="request_optimization",
            payload={
                "job_id": job.job_id,
                "operation": job.operation,
                "status": job.status,
                "snapshot_id": args.snapshot_id,
                "simulation_only": True,
                "approval_eligible": False,
            },
            citations=(citation,),
            warnings=(),
            summary=f"Queued optimization job '{job.job_id}' for snapshot '{args.snapshot_id}'.",
        )

    def _evaluate_intervention(
        self,
        session: Session,
        actor: Principal,
        args: EvaluateInterventionArgs,
        *,
        confirmed_action: ConfirmedAction | None,
    ) -> ToolDispatchOutcome:
        self._require_role(session, actor, SUPERVISOR_ROLES, "evaluate_intervention")
        if (
            not isinstance(confirmed_action, ConfirmedInterventionAction)
            or confirmed_action.intervention_id != args.intervention_id
            or not confirmed_action.confirmed
        ):
            audit(session, actor, "copilot.confirmation_required", args.intervention_id, outcome="denied")
            session.commit()
            raise CopilotToolError(
                409,
                "confirmation_required",
                "Intervention evaluation requires explicit supervisor confirmation, typed parameters, and an Idempotency-Key.",
            )

        intervention_req = confirmed_action.request
        _, binding, request = bound_snapshot(session, intervention_req.snapshot_id, actor)
        if binding.hypothetical:
            raise CopilotToolError(
                409,
                "hypothetical_parent",
                "Use an original non-hypothetical snapshot as the intervention parent.",
            )
        job = enqueue(
            session,
            actor,
            "intervention",
            intervention_req.model_dump(mode="json"),
            confirmed_action.idempotency_key,
            intervention_req.snapshot_id,
        )
        citation = CopilotCitation(
            source_type="api_job",
            source_id=job.job_id,
            version_or_hash=request.fingerprint,
            detail=(
                f"Enqueued hypothetical intervention '{confirmed_action.intervention_id}' "
                f"(kind={intervention_req.kind}, status={job.status})."
            ),
        )
        return ToolDispatchOutcome(
            tool_name="evaluate_intervention",
            payload={
                "job_id": job.job_id,
                "intervention_id": confirmed_action.intervention_id,
                "operation": job.operation,
                "kind": intervention_req.kind,
                "status": job.status,
                "parent_snapshot_id": intervention_req.snapshot_id,
                "hypothetical": True,
                "approval_eligible": False,
            },
            citations=(citation,),
            warnings=("Counterfactual intervention outputs are hypothetical and non-promotable.",),
            summary=f"Queued hypothetical intervention job '{job.job_id}' ({intervention_req.kind}).",
        )
