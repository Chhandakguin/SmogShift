"""Isolated B08 Gemini copilot package (V5.0 Section 53, SECURITY.md Section 7).

Provides single-agent, tool-allowlisted, organization-scoped explanations over
authenticated B06 service interfaces with deterministic fallback (REL02) and
zero new third-party dependencies.
"""

from .client import (
    CopilotConfig,
    GeminiClient,
    GeminiCredentialError,
    GeminiInvalidOutputError,
    GeminiTimeoutError,
    GeminiTransportError,
    GeminiUpstreamError,
)
from .contracts import (
    ALLOWLISTED_TOOLS,
    CompareCandidatePlansArgs,
    ConfirmedInterventionAction,
    ConfirmedOptimizationAction,
    CopilotCitation,
    CopilotMessageRequest,
    CopilotMessageResponse,
    EvaluateInterventionArgs,
    ExplainExcludedTaskArgs,
    GetPlanMetricsArgs,
    RequestOptimizationArgs,
    ToolExecutionRecord,
)
from .router import build_copilot_router
from .service import CopilotService
from .tools import CopilotToolDispatcher, CopilotToolError

__all__ = [
    "ALLOWLISTED_TOOLS",
    "CompareCandidatePlansArgs",
    "ConfirmedInterventionAction",
    "ConfirmedOptimizationAction",
    "CopilotCitation",
    "CopilotConfig",
    "CopilotMessageRequest",
    "CopilotMessageResponse",
    "CopilotService",
    "CopilotToolDispatcher",
    "CopilotToolError",
    "EvaluateInterventionArgs",
    "ExplainExcludedTaskArgs",
    "GeminiClient",
    "GeminiCredentialError",
    "GeminiInvalidOutputError",
    "GeminiTimeoutError",
    "GeminiTransportError",
    "GeminiUpstreamError",
    "GetPlanMetricsArgs",
    "RequestOptimizationArgs",
    "ToolExecutionRecord",
    "build_copilot_router",
]
