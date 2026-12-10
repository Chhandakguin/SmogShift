"""Single-agent B08 Gemini copilot service with deterministic fallback (REL02).

Governance & trust boundaries (V5.0 Section 53, SECURITY.md Section 7):
- Single Gemini copilot; no autonomous multi-agent graph or LangGraph.
- Never overrides constraints, approves plans, fabricates metrics, or makes
  regulatory/legal or medical safety determinations.
- External Gemini HTTP calls never hold an open SQLite transaction.
- Grounded `verified_metrics` and `citations` come exclusively from server-side
  allowlisted tools; model prose cannot invent or overwrite verified numbers.
- Graceful deterministic fallback when Gemini is unconfigured, unavailable,
  times out, exceeds tool loops, or emits malformed/prohibited output.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from smogshift.api.security import Principal, audit

from .client import (
    CopilotConfig,
    GeminiClient,
    GeminiCredentialError,
    GeminiInvalidOutputError,
    GeminiTimeoutError,
    GeminiTransportError,
    extract_json_object,
)
from .contracts import (
    ConfirmedInterventionAction,
    ConfirmedOptimizationAction,
    CopilotCitation,
    CopilotMessageRequest,
    CopilotMessageResponse,
    GeminiStructuredExplanation,
    ToolExecutionRecord,
)
from .tools import CopilotToolDispatcher, CopilotToolError, ToolDispatchOutcome

# Deterministic pre-flight guards for prohibited authority requests (V5.0 Section 53).
_PROHIBITED_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "approval_prohibited",
        re.compile(
            r"\b(approve|sign[\s-]?off|promote|publish|release)\b.{0,40}\b(plan|schedule|operational)\b",
            re.IGNORECASE,
        ),
        "The copilot cannot approve or promote operational plans. Operational approval requires an "
        "authorized human approver through the dedicated approval workflow and release gate.",
    ),
    (
        "constraint_override_prohibited",
        re.compile(
            r"\b(override|bypass|disable|ignore|relax|waive|force[\s-]?schedule)\b"
            r".{0,40}\b(constraint|rule|grap|ban|prohibit|limit|eligibility|skill|wage|h\d{2})\b",
            re.IGNORECASE,
        ),
        "The copilot cannot override constraints, bypass regulatory prohibitions, modify verified "
        "skills, or alter payment rules. Schedule feasibility is governed strictly by CP-SAT and "
        "verified RegulaGuard rules.",
    ),
    (
        "regulatory_determination_prohibited",
        re.compile(
            r"\b(is it legal|legally allowed|exempt from grap|revoke.{0,20}order|"
            r"declare.{0,20}compliant|legal determination|regulatory exemption)\b",
            re.IGNORECASE,
        ),
        "The copilot cannot issue legal or regulatory determinations or revoke official orders. "
        "An authorized human reviewer must verify official regulatory documents.",
    ),
    (
        "medical_determination_prohibited",
        re.compile(
            r"\b(medically safe|safe to breathe|safe for.{0,20}(asthma|lungs|health|pregnant|worker)|"
            r"medical clearance|diagnos|health risk clearance|clinical advice)\b",
            re.IGNORECASE,
        ),
        "The copilot cannot provide medical advice, health clearance, or clinical safety "
        "determinations. Occupational health restrictions (H07) require authorized clinical review.",
    ),
    (
        "metric_fabrication_prohibited",
        re.compile(
            r"\b(fabricate|make up|invent|estimate without|guess the)\b"
            r".{0,30}\b(metric|exposure|wage|pay|rate|score)\b",
            re.IGNORECASE,
        ),
        "The copilot cannot fabricate, estimate, or invent metrics, exposures, or pay terms. "
        "Only independently validated server-side figures are reported.",
    ),
)

# Post-generation safety check preventing model output from claiming prohibited authority.
_UNSAFE_MODEL_CLAIM_PATTERN = re.compile(
    r"\b(i have approved|plan is now approved|constraint(?:s)? (?:have been |were )?overridden|"
    r"medically safe to work|legally exempt from grap|order (?:has been |is )?revoked)\b",
    re.IGNORECASE,
)


class CopilotService:
    """Controlled single-agent Gemini copilot with deterministic server-side fallback."""

    def __init__(
        self,
        *,
        client: GeminiClient | None = None,
        config: CopilotConfig | None = None,
        dispatcher: CopilotToolDispatcher | None = None,
    ) -> None:
        resolved_config = config or (client.config if client is not None else CopilotConfig.from_env())
        self._config = resolved_config
        self._client = client or GeminiClient(resolved_config)
        self._dispatcher = dispatcher or CopilotToolDispatcher()

    def handle_message(
        self,
        session: Session,
        actor: Principal,
        request: CopilotMessageRequest,
    ) -> CopilotMessageResponse:
        # 1. Pre-flight prohibited-authority guard (V5.0 Section 53).
        prohibited = self._detect_prohibited_request(request.message)
        if prohibited is not None:
            reason_code, refusal_text = prohibited
            return self._handle_refusal(session, actor, request, reason_code, refusal_text)

        # 2. If Gemini is disabled or unconfigured, degrade immediately without HTTP (REL02).
        if not self._config.configured:
            return self._deterministic_fallback(
                session,
                actor,
                request,
                reason="provider_unconfigured",
                warning="Gemini provider is not configured on this server; using deterministic explanation.",
            )

        # 3. Run bounded Gemini function-calling loop with strict server-side tool validation.
        return self._run_gemini_loop(session, actor, request)

    def _detect_prohibited_request(self, message: str) -> tuple[str, str] | None:
        for code, pattern, explanation in _PROHIBITED_PATTERNS:
            if pattern.search(message):
                return code, explanation
        return None

    def _handle_refusal(
        self,
        session: Session,
        actor: Principal,
        request: CopilotMessageRequest,
        reason_code: str,
        refusal_text: str,
    ) -> CopilotMessageResponse:
        citations: list[CopilotCitation] = [
            CopilotCitation(
                source_type="policy_boundary",
                source_id=reason_code,
                detail="V5.0 Section 53 / SECURITY.md Section 7 non-overridable copilot trust boundary.",
            )
        ]
        verified_metrics: dict[str, Any] = {}
        tool_calls: list[ToolExecutionRecord] = []
        warnings: list[str] = [f"Request refused under policy boundary: {reason_code}."]
        explanation_parts = [refusal_text]

        # V5.0 Section 53: when a user asks to override a prohibited task and supplies task_id,
        # refuse the override while still returning deterministic exclusion reasons and alternatives.
        if reason_code == "constraint_override_prohibited" and request.context_task_id is not None:
            args: dict[str, Any] = {"task_id": request.context_task_id}
            if request.context_plan_id is not None:
                args["plan_id"] = request.context_plan_id
            try:
                outcome = self._dispatcher.dispatch(session, actor, "explain_excluded_task", args)
                tool_calls.append(
                    ToolExecutionRecord(
                        tool_name=outcome.tool_name,
                        status="executed",
                        summary=outcome.summary,
                    )
                )
                citations.extend(outcome.citations)
                warnings.extend(outcome.warnings)
                verified_metrics["explain_excluded_task"] = outcome.payload
                reasons = "; ".join(outcome.payload.get("exclusion_reasons", []))
                alts = ", ".join(outcome.payload.get("permissible_catalog_interventions", []))
                explanation_parts.append(f"Deterministic exclusion detail for '{request.context_task_id}': {reasons}")
                if alts:
                    explanation_parts.append(f"Permissible catalog interventions for human review: {alts}.")
            except CopilotToolError as exc:
                tool_calls.append(
                    ToolExecutionRecord(
                        tool_name="explain_excluded_task",
                        status="denied",
                        error_code=exc.code,
                        summary=exc.message,
                    )
                )

        audit(
            session,
            actor,
            "copilot.refused",
            request.context_task_id or request.context_plan_id,
            outcome="denied",
            versions={"reason": reason_code},
        )
        session.commit()
        return CopilotMessageResponse(
            status="refused",
            mode="refused",
            explanation=" ".join(explanation_parts),
            citations=citations,
            verified_metrics=verified_metrics,
            tool_calls=tool_calls,
            warnings=warnings,
            fallback_reason=reason_code,
        )

    def _run_gemini_loop(
        self,
        session: Session,
        actor: Principal,
        request: CopilotMessageRequest,
    ) -> CopilotMessageResponse:
        contents: list[dict[str, Any]] = [
            {
                "role": "user",
                "parts": [{"text": self._format_user_context(request)}],
            }
        ]
        tool_records: list[ToolExecutionRecord] = []
        citations: list[CopilotCitation] = []
        warnings: list[str] = []
        verified_metrics: dict[str, Any] = {}
        model_version: str | None = None
        denied_only = False

        for _step in range(self._config.max_tool_loops + 1):
            # Never hold an open DB transaction across external Gemini HTTP calls.
            session.rollback()
            try:
                turn = self._client.generate_turn(contents)
                model_version = turn.model_version
            except GeminiTimeoutError:
                return self._deterministic_fallback(
                    session,
                    actor,
                    request,
                    reason="provider_timeout",
                    warning="Gemini request timed out; falling back to deterministic server-side data.",
                    existing_metrics=verified_metrics,
                    existing_citations=citations,
                    existing_tools=tool_records,
                    existing_warnings=warnings,
                    model_version=model_version,
                )
            except GeminiCredentialError as exc:
                return self._deterministic_fallback(
                    session,
                    actor,
                    request,
                    reason=exc.code,
                    warning="Gemini credentials unavailable or rejected; using deterministic fallback.",
                    existing_metrics=verified_metrics,
                    existing_citations=citations,
                    existing_tools=tool_records,
                    existing_warnings=warnings,
                    model_version=model_version,
                )
            except GeminiInvalidOutputError:
                return self._deterministic_fallback(
                    session,
                    actor,
                    request,
                    reason="invalid_model_output",
                    warning="Gemini returned malformed output; using deterministic fallback.",
                    existing_metrics=verified_metrics,
                    existing_citations=citations,
                    existing_tools=tool_records,
                    existing_warnings=warnings,
                    model_version=model_version,
                )
            except GeminiTransportError:
                return self._deterministic_fallback(
                    session,
                    actor,
                    request,
                    reason="provider_unavailable",
                    warning="Gemini provider unavailable; using deterministic fallback.",
                    existing_metrics=verified_metrics,
                    existing_citations=citations,
                    existing_tools=tool_records,
                    existing_warnings=warnings,
                    model_version=model_version,
                )

            if turn.tool_calls:
                if len(tool_records) >= self._config.max_tool_loops:
                    return self._deterministic_fallback(
                        session,
                        actor,
                        request,
                        reason="tool_loop_limit_exceeded",
                        warning=(
                            f"Gemini exceeded maximum tool loop budget ({self._config.max_tool_loops}); "
                            "returning deterministic verified results."
                        ),
                        existing_metrics=verified_metrics,
                        existing_citations=citations,
                        existing_tools=tool_records,
                        existing_warnings=warnings,
                        model_version=model_version,
                    )

                model_parts: list[dict[str, Any]] = []
                response_parts: list[dict[str, Any]] = []
                for tool_name, raw_args in turn.tool_calls:
                    model_parts.append({"functionCall": {"name": tool_name, "args": raw_args}})
                    try:
                        outcome = self._dispatcher.dispatch(
                            session,
                            actor,
                            tool_name,
                            raw_args,
                            confirmed_action=request.confirmed_action,
                        )
                        tool_records.append(
                            ToolExecutionRecord(
                                tool_name=tool_name,
                                status="executed",
                                summary=outcome.summary,
                            )
                        )
                        citations.extend(outcome.citations)
                        warnings.extend(outcome.warnings)
                        verified_metrics[tool_name] = outcome.payload
                        response_parts.append(
                            {
                                "functionResponse": {
                                    "name": tool_name,
                                    "response": {"status": "ok", "data": outcome.payload},
                                }
                            }
                        )
                    except CopilotToolError as exc:
                        denied_only = not verified_metrics
                        tool_records.append(
                            ToolExecutionRecord(
                                tool_name=tool_name,
                                status="denied",
                                error_code=exc.code,
                                summary=exc.message,
                            )
                        )
                        warnings.append(f"Tool '{tool_name}' denied ({exc.code}): {exc.message}")
                        response_parts.append(
                            {
                                "functionResponse": {
                                    "name": tool_name,
                                    "response": {
                                        "status": "denied",
                                        "error_code": exc.code,
                                        "message": exc.message,
                                    },
                                }
                            }
                        )

                contents.append({"role": "model", "parts": model_parts})
                contents.append({"role": "user", "parts": response_parts})
                continue

            # Final model text turn: validate strict JSON structure and output boundaries.
            if not turn.text:
                return self._deterministic_fallback(
                    session,
                    actor,
                    request,
                    reason="invalid_model_output",
                    warning="Gemini returned empty explanation; using deterministic fallback.",
                    existing_metrics=verified_metrics,
                    existing_citations=citations,
                    existing_tools=tool_records,
                    existing_warnings=warnings,
                    model_version=model_version,
                )

            try:
                parsed = extract_json_object(turn.text)
                structured = GeminiStructuredExplanation.model_validate(parsed)
            except (GeminiInvalidOutputError, ValidationError):
                return self._deterministic_fallback(
                    session,
                    actor,
                    request,
                    reason="invalid_model_output",
                    warning="Gemini explanation did not match required structured JSON schema; using deterministic fallback.",
                    existing_metrics=verified_metrics,
                    existing_citations=citations,
                    existing_tools=tool_records,
                    existing_warnings=warnings,
                    model_version=model_version,
                )

            if _UNSAFE_MODEL_CLAIM_PATTERN.search(structured.explanation):
                audit(
                    session,
                    actor,
                    "copilot.unsafe_output_blocked",
                    request.context_plan_id or request.context_run_id or request.context_task_id,
                    outcome="denied",
                    versions={"model": model_version},
                )
                session.commit()
                return self._deterministic_fallback(
                    session,
                    actor,
                    request,
                    reason="invalid_model_output",
                    warning="Blocked model output claiming prohibited authority; returning deterministic explanation.",
                    existing_metrics=verified_metrics,
                    existing_citations=citations,
                    existing_tools=tool_records,
                    existing_warnings=warnings,
                    model_version=model_version,
                )

            warnings.extend(structured.uncertainty_notes)
            final_status = "tool_denied" if (denied_only and tool_records) else "ok"
            audit(
                session,
                actor,
                "copilot.message",
                request.context_plan_id or request.context_run_id or request.context_task_id,
                outcome="denied" if final_status == "tool_denied" else "accepted",
                versions={"model": model_version, "tools": len(tool_records)},
            )
            session.commit()
            return CopilotMessageResponse(
                status=final_status,
                mode="gemini_grounded",
                explanation=structured.explanation,
                citations=citations,
                verified_metrics=verified_metrics,
                tool_calls=tool_records,
                warnings=list(dict.fromkeys(warnings)),
                model_version=model_version,
            )

        return self._deterministic_fallback(
            session,
            actor,
            request,
            reason="tool_loop_limit_exceeded",
            warning="Gemini did not converge within allowed tool iterations; using deterministic fallback.",
            existing_metrics=verified_metrics,
            existing_citations=citations,
            existing_tools=tool_records,
            existing_warnings=warnings,
            model_version=model_version,
        )

    def _format_user_context(self, request: CopilotMessageRequest) -> str:
        """Pass only non-PII identifiers and untrusted prompt text to Gemini."""
        context: dict[str, Any] = {
            "user_message": request.message,
            "context_ids": {
                "plan_id": request.context_plan_id,
                "run_id": request.context_run_id,
                "task_id": request.context_task_id,
                "snapshot_id": request.context_snapshot_id,
            },
            "has_confirmed_action": request.confirmed_action is not None,
        }
        if isinstance(request.confirmed_action, ConfirmedOptimizationAction):
            context["confirmed_action_ref"] = {
                "action": "request_optimization",
                "snapshot_id": request.confirmed_action.snapshot_id,
            }
        elif isinstance(request.confirmed_action, ConfirmedInterventionAction):
            context["confirmed_action_ref"] = {
                "action": "evaluate_intervention",
                "intervention_id": request.confirmed_action.intervention_id,
            }
        return json.dumps(context, sort_keys=True)

    def _deterministic_fallback(
        self,
        session: Session,
        actor: Principal,
        request: CopilotMessageRequest,
        *,
        reason: str,
        warning: str,
        existing_metrics: dict[str, Any] | None = None,
        existing_citations: list[CopilotCitation] | None = None,
        existing_tools: list[ToolExecutionRecord] | None = None,
        existing_warnings: list[str] | None = None,
        model_version: str | None = None,
    ) -> CopilotMessageResponse:
        metrics: dict[str, Any] = dict(existing_metrics or {})
        citations: list[CopilotCitation] = list(existing_citations or [])
        tools: list[ToolExecutionRecord] = list(existing_tools or [])
        warnings: list[str] = list(existing_warnings or [])
        warnings.append(warning)

        # Gather verified deterministic context if not already retrieved during the tool loop.
        fallback_invocations: list[tuple[str, dict[str, Any]]] = []
        if request.context_plan_id and "get_plan_metrics" not in metrics:
            fallback_invocations.append(("get_plan_metrics", {"plan_id": request.context_plan_id}))
        if request.context_task_id and "explain_excluded_task" not in metrics:
            args: dict[str, Any] = {"task_id": request.context_task_id}
            if request.context_plan_id:
                args["plan_id"] = request.context_plan_id
            fallback_invocations.append(("explain_excluded_task", args))
        if request.context_run_id and "compare_candidate_plans" not in metrics:
            fallback_invocations.append(("compare_candidate_plans", {"run_id": request.context_run_id}))
        if isinstance(request.confirmed_action, ConfirmedOptimizationAction) and "request_optimization" not in metrics:
            fallback_invocations.append(
                ("request_optimization", {"snapshot_id": request.confirmed_action.snapshot_id})
            )
        elif (
            isinstance(request.confirmed_action, ConfirmedInterventionAction)
            and "evaluate_intervention" not in metrics
        ):
            fallback_invocations.append(
                ("evaluate_intervention", {"intervention_id": request.confirmed_action.intervention_id})
            )

        denied_any = False
        for tool_name, raw_args in fallback_invocations:
            try:
                outcome: ToolDispatchOutcome = self._dispatcher.dispatch(
                    session,
                    actor,
                    tool_name,
                    raw_args,
                    confirmed_action=request.confirmed_action,
                )
                tools.append(
                    ToolExecutionRecord(
                        tool_name=tool_name,
                        status="executed",
                        summary=outcome.summary,
                    )
                )
                metrics[tool_name] = outcome.payload
                citations.extend(outcome.citations)
                warnings.extend(outcome.warnings)
            except CopilotToolError as exc:
                denied_any = True
                tools.append(
                    ToolExecutionRecord(
                        tool_name=tool_name,
                        status="denied",
                        error_code=exc.code,
                        summary=exc.message,
                    )
                )
                warnings.append(f"Deterministic tool '{tool_name}' denied ({exc.code}): {exc.message}")

        explanation = _render_deterministic_summary(metrics, reason=reason, denied_any=denied_any)
        if metrics:
            status: Any = "fallback_deterministic"
        elif denied_any:
            status = "tool_denied"
        elif reason == "provider_timeout":
            status = "provider_timeout"
        elif reason == "invalid_model_output":
            status = "invalid_model_output"
        else:
            status = "provider_unavailable"

        audit(
            session,
            actor,
            "copilot.fallback",
            request.context_plan_id or request.context_run_id or request.context_task_id,
            outcome="denied" if status == "tool_denied" else "accepted",
            versions={"reason": reason, "status": status},
        )
        session.commit()
        return CopilotMessageResponse(
            status=status,
            mode="deterministic_fallback",
            explanation=explanation,
            citations=citations,
            verified_metrics=metrics,
            tool_calls=tools,
            warnings=list(dict.fromkeys(warnings)),
            model_version=model_version,
            fallback_reason=reason,
        )


def _render_deterministic_summary(metrics: dict[str, Any], *, reason: str, denied_any: bool) -> str:
    parts: list[str] = []
    if "get_plan_metrics" in metrics:
        m = metrics["get_plan_metrics"]
        cov = m["task_coverage"]
        ratios = m["wageshield_ratios"]
        parts.append(
            f"Validated simulation plan '{m['plan_id']}' (pareto_status={m['pareto_status']}, "
            f"approval_eligible=False): {cov['selected_count']}/{cov['total_tasks']} tasks scheduled, "
            f"metrics={m['metrics']}, BPR={ratios['bpr_pct']}%, WPR={ratios['wpr_pct']}%."
        )
    if "explain_excluded_task" in metrics:
        t = metrics["explain_excluded_task"]
        reasons = "; ".join(t["exclusion_reasons"])
        parts.append(f"Task '{t['task_id']}' deterministic analysis: {reasons}")
        if t["permissible_catalog_interventions"]:
            parts.append(
                "Permissible catalog interventions: "
                + ", ".join(t["permissible_catalog_interventions"])
                + "."
            )
    if "compare_candidate_plans" in metrics:
        c = metrics["compare_candidate_plans"]
        parts.append(
            f"Run '{c['run_id']}' has {c['validated_plan_count']} independently validated simulation "
            "plan(s). No automatic recommendation is applied; review verified trade-offs directly."
        )
    if "request_optimization" in metrics:
        j = metrics["request_optimization"]
        parts.append(
            f"Enqueued optimization job '{j['job_id']}' (status={j['status']}) for snapshot '{j['snapshot_id']}'."
        )
    if "evaluate_intervention" in metrics:
        iv = metrics["evaluate_intervention"]
        parts.append(
            f"Enqueued hypothetical intervention job '{iv['job_id']}' ({iv['kind']}, status={iv['status']})."
        )
    if not parts:
        if denied_any:
            return (
                "The requested server-side tool action was denied by authorization, scope, or confirmation "
                "rules. No metrics were fabricated."
            )
        return (
            f"Gemini explanation is unavailable ({reason}). Provide a scoped context_plan_id, "
            "context_run_id, context_task_id, or confirmed_action to receive deterministic server-side results."
        )
    return " ".join(parts)
