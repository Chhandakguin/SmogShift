"""FastAPI app factory; OpenAPI generation needs no live credentials or database."""
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from smogshift.core.contracts import HealthResponse
from smogshift.database import create_sqlite_engine, create_session_factory
from .routes import router
from smogshift.copilot import build_copilot_router
from .security import ApiError


def health() -> HealthResponse:
    return HealthResponse(status="ok",service="smogshift-api")


class BodyLimit:
    def __init__(self,app): self.app=app

    async def __call__(self,scope,receive,send):
        if scope["type"]!="http":
            return await self.app(scope,receive,send)
        size=0
        chunks=[]
        while True:
            message=await receive()
            if message["type"]=="http.disconnect": return
            size+=len(message.get("body",b""))
            if size>4_000_000:
                response=JSONResponse(status_code=413,content={"error":{"code":"request_size","message":"Request exceeds 4,000,000 bytes"}})
                return await response(scope,receive,send)
            chunks.append(message.get("body",b""))
            if not message.get("more_body",False): break
        sent=False
        async def bounded_receive():
            nonlocal sent
            if sent: return await receive()
            sent=True
            return {"type":"http.request","body":b"".join(chunks),"more_body":False}
        await self.app(scope,bounded_receive,send)


def create_app(session_factory=None, copilot_service=None):
    @asynccontextmanager
    async def lifespan(app):
        engine=None
        if session_factory is None:
            engine=create_sqlite_engine(os.environ.get("SMOGSHIFT_DATABASE_URL","sqlite:///smogshift.db"))
            app.state.session_factory=create_session_factory(engine)
        yield
        if engine is not None: engine.dispose()

    app=FastAPI(title="SmogShift API",version="1.0.0",lifespan=lifespan,
        description="Authenticated simulation planning API. Operational approval remains gated; Gemini is B08.")
    if session_factory is not None: app.state.session_factory=session_factory
    app.add_middleware(BodyLimit)

    @app.exception_handler(ApiError)
    async def api_error(request,exc):
        headers={"WWW-Authenticate":"Bearer"} if exc.status==401 else None
        return JSONResponse(status_code=exc.status,content={"error":{"code":exc.code,"message":exc.message}},headers=headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request,exc):
        return JSONResponse(status_code=422,content={"error":{"code":"invalid_request","message":"Request does not match the published schema"}})

    @app.exception_handler(ValueError)
    async def domain_error(request,exc):
        return JSONResponse(status_code=409,content={"error":{"code":"domain_validation_failed","message":str(exc)}})

    app.get("/health",response_model=HealthResponse,tags=["Health"])(health)

    app.include_router(router)
    app.include_router(build_copilot_router(copilot_service))
    return app


app=create_app()
