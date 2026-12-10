"""Strict Pydantic v2 contracts for the isolated B08 Gemini copilot.

All prompt text and model-emitted tool arguments are treated as untrusted inputs
(V5.0 Section 53, SECURITY.md Sections 5 & 7). Side-effecting tools require
explicit request-level human confirmation; the LLM cannot synthesize approval.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from smogshift.api.contracts import Id, InterventionRequest

# V5.0 Section 53 & SECURITY.md Section 7 exact allowlisted tool registry.
ALLOWLISTED_TOOLS: frozenset[str] = frozenset(
    {
        "get_plan_metrics",
        "explain_excluded_task",
        "compare_candidate_plans",
        "request_optimization",
        "evaluate_intervention",
    }
)

IdempotencyKey = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[\x21-\x7e]+$")]


class StrictCopilotModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


# --- Tool Argument Contracts (Server-Side Validation) ---


class GetPlanMetricsArgs(StrictCopilotModel):
    plan_id: Id


class ExplainExcludedTaskArgs(StrictCopilotModel):
    task_id: Id
    plan_id: Id | None = None


class CompareCandidatePlansArgs(StrictCopilotModel):
    run_id: Id


class RequestOptimizationArgs(StrictCopilotModel):
    snapshot_id: Id


class EvaluateInterventionArgs(StrictCopilotModel):
    intervention_id: Id


# --- Explicit Human-Confirmed Side-Effect Payloads ---


class ConfirmedOptimizationAction(StrictCopilotModel):
    """Human-confirmed optimization request supplied at the HTTP request boundary."""

    action: Literal["request_optimization"] = "request_optimization"
    confirmed: Literal[True]
    snapshot_id: Id
    idempotency_key: IdempotencyKey


class ConfirmedInterventionAction(StrictCopilotModel):
    """Human-confirmed counterfactual intervention supplied at the HTTP request boundary."""

    action: Literal["evaluate_intervention"] = "evaluate_intervention"
    confirmed: Literal[True]
    intervention_id: Id
    idempotency_key: IdempotencyKey
    request: InterventionRequest


ConfirmedAction = Annotated[
    ConfirmedOptimizationAction | ConfirmedInterventionAction,
    Field(discriminator="action"),
]


# --- Transport Request & Structured Response Contracts ---


class CopilotMessageRequest(StrictCopilotModel):
    """POST /copilot/message request body."""

    message: Annotated[str, Field(min_length=1, max_length=4000)]
    context_plan_id: Id | None = None
    context_run_id: Id | None = None
    context_task_id: Id | None = None
    context_snapshot_id: Id | None = None
    confirmed_action: ConfirmedAction | None = None


class CopilotCitation(StrictCopilotModel):
    """Grounded provenance reference attached strictly by server-side tool results."""

    source_type: Literal[
        "candidate_plan",
        "optimization_run",
        "snapshot",
        "task_eligibility",
        "regulatory_rule",
        "api_job",
        "policy_boundary",
    ]
    source_id: str
    version_or_hash: str | None = None
    detail: str


class ToolExecutionRecord(StrictCopilotModel):
    """Auditable record of each allowlisted or blocked tool invocation."""

    tool_name: str
    status: Literal["executed", "denied", "failed"]
    error_code: str | None = None
    summary: str


class GeminiStructuredExplanation(StrictCopilotModel):
    """Expected JSON schema for the model's final explanatory turn."""

    explanation: Annotated[str, Field(min_length=1, max_length=6000)]
    cited_source_ids: list[str] = Field(default_factory=list, max_length=64)
    uncertainty_notes: list[str] = Field(default_factory=list, max_length=16)


class CopilotMessageResponse(StrictCopilotModel):
    """Structured copilot response; simulation-only and never performs operational approval."""

    status: Literal[
        "ok",
        "fallback_deterministic",
        "refused",
        "tool_denied",
        "provider_unavailable",
        "provider_timeout",
        "invalid_model_output",
    ]
    mode: Literal["gemini_grounded", "deterministic_fallback", "refused"]
    simulation_only: Literal[True] = True
    approval_performed: Literal[False] = False
    explanation: str
    citations: list[CopilotCitation] = Field(default_factory=list)
    verified_metrics: dict[str, Any] = Field(default_factory=dict)
    tool_calls: list[ToolExecutionRecord] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    model_version: str | None = None
    fallback_reason: str | None = None
