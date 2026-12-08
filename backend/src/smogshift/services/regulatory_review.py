"""Reviewed evidence and immutable source bindings. Reviewer authentication belongs to B06."""
import hashlib
import json
from datetime import datetime, timezone
from sqlalchemy import select
from smogshift.database.models import (
    RegulatoryDocument, RegulatoryRule, RegulatoryActivation, RegulatoryReview,
    RegulatoryChange, OperationalBinding, Worksite, Task, WorkZone, TaskEligibilityDecision,
)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str,
                                     allow_nan=False).encode()).hexdigest()


def rows_version(rows):
    return digest(sorted(
        [{c.name: getattr(row, c.name) for c in row.__table__.columns} for row in rows],
        key=lambda row: json.dumps(row, sort_keys=True, default=str),
    ))


def regulatory_version(session, jurisdiction):
    docs = session.scalars(select(RegulatoryDocument).where(
        RegulatoryDocument.jurisdiction_id == jurisdiction).execution_options(populate_existing=True)).all()
    ids = [d.document_id for d in docs]
    rules = session.scalars(select(RegulatoryRule).where(RegulatoryRule.document_id.in_(ids))
                            .execution_options(populate_existing=True)).all()
    acts = session.scalars(select(RegulatoryActivation).where(
        RegulatoryActivation.jurisdiction_id == jurisdiction).execution_options(populate_existing=True)).all()
    changes = session.scalars(select(RegulatoryChange).where(
        RegulatoryChange.jurisdiction_id == jurisdiction).execution_options(populate_existing=True)).all()
    return digest([rows_version(rows) for rows in (docs, rules, acts, changes)])


def _record_review(session, *, review_id, organization_id, site_id, jurisdiction_id,
                  reviewer_id, evidence_reference, reviewed_at, valid_from, valid_until,
                  document_hashes, rule_outcomes, coverage):
    """Persist explicit reviewed scope and source versions; ingestion cannot supply a success flag.

    Coverage maps task IDs to per-slot rule IDs. Each rule outcome explicitly records
    activation evidence and resolution of conditional permissions.
    """
    if not all(isinstance(v, str) and v.strip() for v in
               (reviewer_id, evidence_reference, organization_id, site_id, jurisdiction_id)):
        raise ValueError("Explicit reviewed evidence and scope required")
    if reviewed_at.tzinfo is None or reviewed_at > datetime.now(timezone.utc):
        raise ValueError("Invalid review time")
    if not document_hashes or not coverage or not rule_outcomes:
        raise ValueError("Explicit document, rule and coverage review required")
    site = session.get(Worksite, site_id)
    if site is None or site.organization_id != organization_id or site.jurisdiction_id != jurisdiction_id:
        raise ValueError("Review site scope mismatch")
    registry_docs = session.scalars(select(RegulatoryDocument).where(
        RegulatoryDocument.jurisdiction_id == jurisdiction_id)).all()
    if set(document_hashes) != {doc.document_id for doc in registry_docs}:
        raise ValueError("Review must account for the complete jurisdiction document registry")
    for document_id, expected_hash in document_hashes.items():
        doc = session.get(RegulatoryDocument, document_id)
        if doc is None or doc.document_hash != expected_hash or doc.jurisdiction_id != jurisdiction_id:
            raise ValueError("Review document hash or jurisdiction mismatch")
    for rule_id, outcome in rule_outcomes.items():
        rule = session.get(RegulatoryRule, rule_id)
        if rule is None or rule.document_id not in document_hashes:
            raise ValueError("Review rule is outside reviewed documents")
        if outcome.get("activation") not in {"active", "inactive", "revoked"} or not outcome.get("evidence"):
            raise ValueError("Explicit activation evidence required")
        if outcome.get("conditional") not in {"satisfied", "unresolved", "not_applicable"}:
            raise ValueError("Explicit conditional review outcome required")
    for slots in coverage.values():
        if not slots or any(not refs or set(refs) - rule_outcomes.keys() for refs in slots):
            raise ValueError("Coverage must reference reviewed rules for every slot")
    start, end = datetime.fromisoformat(valid_from), datetime.fromisoformat(valid_until)
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ValueError("Review requires an explicit effective interval")
    row = RegulatoryReview(
        review_id=review_id, organization_id=organization_id, site_id=site_id,
        jurisdiction_id=jurisdiction_id, reviewer_id=reviewer_id,
        evidence_reference=evidence_reference, reviewed_at=reviewed_at,
        valid_from=valid_from, valid_until=valid_until,
        evidence_json=json.dumps(dict(document_hashes=document_hashes,
                                     rule_outcomes=rule_outcomes, coverage=coverage), sort_keys=True),
        source_version=regulatory_version(session, jurisdiction_id),
    )
    session.add(row)
    session.flush()
    # Persist deterministic decisions from reviewed source rows, never caller-supplied statuses.
    from datetime import timedelta
    from smogshift.services.eligibility import evaluate_task_eligibility
    for task_id, slots in coverage.items():
        task = session.get(Task, task_id)
        if task is None or task.organization_id != organization_id or task.site_id != site_id:
            raise ValueError("Review task scope mismatch")
        zone = session.get(WorkZone, task.zone_id)
        if start + timedelta(minutes=30 * len(slots)) != end:
            raise ValueError("Reviewed slot coverage must match the effective interval")
        for index, refs in enumerate(slots):
            at = start + timedelta(minutes=30 * index)
            rules = []
            for rule_id in refs:
                rule = session.get(RegulatoryRule, rule_id)
                outcome = rule_outcomes[rule_id]
                rules.append(dict(
                    rule_id=rule_id, jurisdiction_id=jurisdiction_id, task_category=rule.task_category,
                    applicable_zone_types=json.loads(rule.applicable_zone_types),
                    effective_from=rule.effective_from, effective_until=rule.effective_until,
                    effect=rule.effect, verification_status="verified",
                    activation_status=outcome["activation"], conditional_outcome=outcome["conditional"],
                    reviewed_evidence=outcome["evidence"]))
            result = evaluate_task_eligibility(task_id=task_id, task_category=task.task_category,
                zone_type=zone.environment_type, jurisdiction_id=jurisdiction_id, at_date=at.isoformat(),
                regulatory_fresh=True, rules=rules, timezone_name=site.timezone)
            session.add(TaskEligibilityDecision(
                decision_id=f"{review_id}:{task_id}:{index}", organization_id=organization_id,
                task_id=task_id, slot_interval=at.isoformat()+"/"+(at+timedelta(minutes=30)).isoformat(),
                regulatory_snapshot_ref=review_id, status=result["status"], reason=result["reason"],
                rule_references_json=json.dumps(result["rule_references"])))
    session.flush()
    return row



def record_review(session, **review):
    """Atomic evidence and derived decisions; the caller owns the surrounding transaction."""
    with session.begin_nested():
        return _record_review(session, **review)
