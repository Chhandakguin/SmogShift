"""FastAPI application entry point for SmogShift."""

from fastapi import FastAPI

from smogshift.core.contracts import HealthResponse

app = FastAPI(title="SmogShift API", version="0.1.0")


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Return service health status."""
    return HealthResponse(status="ok", service="smogshift-api")
