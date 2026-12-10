"""Durable API jobs: scoped idempotency, atomic claims, expiry recovery and fenced writes."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from sqlalchemy import select, update, text, func
from smogshift.database.models import ApiJob
from .contracts import JobResponse
from .security import ApiError, audit


def enqueue(session,actor,operation,payload,key,snapshot_id=None):
    if not key or len(key)>128 or not key.isascii() or any(ord(c)<33 for c in key):
        raise ApiError(422,"idempotency_key_required","Supply an ASCII Idempotency-Key of 1–128 visible characters")
    canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False)
    digest=hashlib.sha256(canonical.encode()).hexdigest()
    session.execute(text("UPDATE api_jobs SET status=status WHERE 0"))
    existing=session.scalars(select(ApiJob).where(ApiJob.organization_id==actor.organization_id,
        ApiJob.operation==operation,ApiJob.idempotency_key==key)).one_or_none()
    if existing:
        if existing.request_hash!=digest:
            raise ApiError(409,"idempotency_conflict","Idempotency key was used with a different request")
        session.commit()
        return existing
    queued=session.scalar(select(func.count()).select_from(ApiJob).where(
        ApiJob.organization_id==actor.organization_id,ApiJob.status.in_(["queued","running"])))
    if queued>=4:
        raise ApiError(429,"job_quota","Organization already has four active jobs")
    row=ApiJob(job_id=uuid4().hex,organization_id=actor.organization_id,actor_id=actor.actor_id,
        operation=operation,idempotency_key=key,request_hash=digest,payload_json=canonical,snapshot_id=snapshot_id)
    session.add(row)
    audit(session,actor,"job.enqueued",row.job_id,versions={"request":digest,"snapshot":snapshot_id})
    session.commit()
    return row


def job_response(job):
    result=json.loads(job.result_json)
    return JobResponse(job_id=job.job_id,operation=job.operation,status=job.status,
        solver_statuses=result.get("solver_statuses",[]),result_run_id=job.result_run_id,
        error_code=job.error_code,attempts=job.attempts,result=result)


def claim(session):
    now=datetime.now(timezone.utc)
    session.execute(text("UPDATE api_jobs SET status=status WHERE 0"))
    expired=(ApiJob.status=="running") & (ApiJob.lease_expires_at<=now)
    session.execute(update(ApiJob).where(expired,ApiJob.attempts<2).values(
        status="queued",lease_token=None,lease_expires_at=None,updated_at=now,error_code="lease_expired"))
    session.execute(update(ApiJob).where(expired,ApiJob.attempts>=2).values(
        status="failed",lease_token=None,lease_expires_at=None,updated_at=now,error_code="retry_exhausted"))
    row=session.scalars(select(ApiJob).where(ApiJob.status=="queued").order_by(ApiJob.created_at,ApiJob.job_id)).first()
    if row is None:
        session.commit();return None
    token=uuid4().hex
    row.status="running";row.lease_token=token;row.lease_expires_at=now+timedelta(seconds=120)
    row.attempts+=1;row.updated_at=now
    session.commit()
    return row.job_id,token


def fence(session,job_id,token):
    now=datetime.now(timezone.utc)
    count=session.execute(update(ApiJob).where(ApiJob.job_id==job_id,ApiJob.status=="running",
        ApiJob.lease_token==token,ApiJob.lease_expires_at>now).values(updated_at=now)
        .execution_options(synchronize_session=False)).rowcount
    if count!=1:
        session.rollback()
        raise ApiError(409,"lease_lost","Job ownership expired or was cancelled")
    return session.get(ApiJob,job_id,populate_existing=True)


def finish(session,job_id,token,*,status,result=None,run_id=None,error=None):
    job=fence(session,job_id,token)
    job.status=status;job.result_json=json.dumps(result or {},sort_keys=True,allow_nan=False)
    job.result_run_id=run_id;job.error_code=error;job.lease_token=None;job.lease_expires_at=None
    from .security import Principal
    audit(session,Principal(job.actor_id,job.organization_id,frozenset()),"job."+status,job_id,
          versions={"request":job.request_hash,"run":run_id})
    session.commit()
