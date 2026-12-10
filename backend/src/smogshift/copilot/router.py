"""Isolated FastAPI router factory for POST /copilot/message (B08).

Not wired into `smogshift.api.main` or `smogshift.api.routes` yet; mount via
`app.include_router(build_copilot_router())` once B08 integration is authorized.
"""

from fastapi import APIRouter, Depends

from smogshift.api.contracts import ErrorResponse
from smogshift.api.security import db_session, require_roles

from .contracts import CopilotMessageRequest, CopilotMessageResponse
from .service import CopilotService


def build_copilot_router(service: CopilotService | None = None) -> APIRouter:
    """Create an authenticated APIRouter exposing POST /copilot/message."""
    resolved_service = service or CopilotService()
    read_roles = require_roles("supervisor", "reviewer", "approver")
    router = APIRouter(
        responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 413, 422, 429)}
    )

    @router.post("/copilot/message", response_model=CopilotMessageResponse, tags=["Copilot"])
    def copilot_message(
        body: CopilotMessageRequest,
        actor=Depends(read_roles),
        session=Depends(db_session),
    ) -> CopilotMessageResponse:
        return resolved_service.handle_message(session, actor, body)

    return router
