"""IMP-023 opaque bearer credentials. Organization and roles never come from headers/body."""
import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from smogshift.database.models import ApiAuditEvent, ApiCredential

bearer = HTTPBearer(auto_error=False)
ROLES = frozenset({"supervisor", "reviewer", "approver"})


class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


@dataclass(frozen=True)
class Principal:
    actor_id: str
    organization_id: str
    roles: frozenset[str]


def audit(session, principal, action, target=None, outcome="accepted", versions=None):
    session.add(ApiAuditEvent(event_id=uuid4().hex,
        actor_id=principal.actor_id if principal else None,
        organization_id=principal.organization_id if principal else None,
        action=action,target_id=target,outcome=outcome,
        versions_json=json.dumps(versions or {},sort_keys=True)))


def provision_credential(session, *, actor_id, organization_id, roles, expires_at):
    """Trusted server-side administration only; returns a random token ONCE. Caller commits."""
    if not actor_id.strip() or not set(roles) or not set(roles) <= ROLES:
        raise ValueError("Explicit actor and recognized roles required")
    if expires_at.tzinfo is None:
        raise ValueError("Credential must have an explicit future aware expiry")
    expires_at = expires_at.astimezone(timezone.utc)  # S02: normalize to UTC before persistence (SQLite stores naive)
    if expires_at <= datetime.now(timezone.utc):
        raise ValueError("Credential must have an explicit future aware expiry")
    token = secrets.token_urlsafe(32)
    session.add(ApiCredential(token_hash=hashlib.sha256(token.encode()).hexdigest(),
        actor_id=actor_id,organization_id=organization_id,roles_json=json.dumps(sorted(set(roles))),
        expires_at=expires_at,revoked=False))
    session.flush()
    audit(session,Principal(actor_id,organization_id,frozenset(roles)),"credential.provisioned")
    return token


def principal(request: Request, credential: HTTPAuthorizationCredentials | None = Depends(bearer)):
    authenticated = None
    if credential and credential.scheme.lower() == "bearer" and 32 <= len(credential.credentials) <= 256:
        digest = hashlib.sha256(credential.credentials.encode()).hexdigest()
        with request.app.state.session_factory() as session:
            row = session.get(ApiCredential,digest)
            if row is not None:
                expiry=row.expires_at.replace(tzinfo=timezone.utc) if row.expires_at.tzinfo is None else row.expires_at
                roles=json.loads(row.roles_json)
                if not row.revoked and expiry > datetime.now(timezone.utc) and isinstance(roles,list) and set(roles) <= ROLES:
                    authenticated=Principal(row.actor_id,row.organization_id,frozenset(roles))
    if authenticated is None:
        with request.app.state.session_factory() as session:
            audit(session,None,"authentication",outcome="denied")
            session.commit()
        raise ApiError(401,"unauthenticated","Valid bearer credentials are required")
    request.state.principal=authenticated
    return authenticated


def require_roles(*allowed):
    def dependency(request: Request, actor=Depends(principal)):
        if not actor.roles.intersection(allowed):
            with request.app.state.session_factory() as session:
                audit(session,actor,"authorization",outcome="denied")
                session.commit()
            raise ApiError(403,"forbidden","This action requires an authorized role")
        return actor
    return dependency


def scoped(session, model, key, value, actor):
    row = session.scalars(select(model).where(getattr(model,key)==value,
        model.organization_id==actor.organization_id).execution_options(populate_existing=True)).one_or_none()
    if row is None:
        # Same response for absent and cross-organization IDs; deny attempts are audited.
        audit(session,actor,"scoped_lookup",str(value),"denied")
        session.commit()
        raise ApiError(404,"not_found","Resource not found")
    return row


def db_session(request: Request):
    with request.app.state.session_factory() as session:
        yield session
