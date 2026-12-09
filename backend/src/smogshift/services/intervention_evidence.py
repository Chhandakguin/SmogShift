"""IMP-022 trusted local review records, consumed independently of caller assertions."""
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from smogshift.database.models import InterventionAuthorization


def require_authorization(session, authorization_id, inputs, *, kinds, now=None):
    row = session.scalars(select(InterventionAuthorization).where(
        InterventionAuthorization.organization_id == inputs.organization_id,
        InterventionAuthorization.authorization_id == authorization_id,
    ).execution_options(populate_existing=True)).one_or_none()
    ref = now or datetime.now(timezone.utc)
    if row is None or row.kind not in kinds or not row.reviewer_id.strip() or not row.evidence_reference.strip():
        raise ValueError("Authoritative reviewed intervention evidence is required")
    start, end = datetime.fromisoformat(row.valid_from), datetime.fromisoformat(row.valid_until)
    horizon = datetime.fromisoformat(inputs.horizon_start)
    reviewed = row.reviewed_at.replace(tzinfo=timezone.utc) if row.reviewed_at.tzinfo is None else row.reviewed_at
    if any(d.tzinfo is None for d in (start,end,horizon,ref)) or reviewed > ref:
        raise ValueError("Invalid intervention review timestamp")
    if not start <= horizon < end or horizon + timedelta(minutes=30*inputs.slot_count) > end:
        raise ValueError("Reviewed intervention interval does not cover horizon")
    return row


def record_intervention_authorization(session, **fields):
    """Explicit reviewed amount/kind and release; no default obligation or inferred approval."""
    row = InterventionAuthorization(**fields)
    if not row.reviewer_id or not row.reviewer_id.strip() or not row.evidence_reference or not row.evidence_reference.strip():
        raise ValueError("Explicit reviewer and documentary evidence are required")
    start, end = datetime.fromisoformat(row.valid_from), datetime.fromisoformat(row.valid_until)
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ValueError("Explicit aware valid interval is required")
    if row.reviewed_at.tzinfo is None or row.reviewed_at > datetime.now(timezone.utc):
        raise ValueError("Invalid review time")
    if row.kind != "backlog_release" and (type(row.amount_paise) is not int or row.amount_paise < 0):
        raise ValueError("Explicit nonnegative integer entitlement in paise required")
    session.add(row)
    session.flush()
    return row
