"""Immutable canonical JSON snapshots with SHA-256 content hashing (docs/DATABASE.md)."""

import hashlib
import json
from typing import Any

from sqlalchemy.orm import Session

from smogshift.core.inputs import OptimizationInput
from smogshift.database.models import Snapshot


def canonical_json(payload: dict[str, Any]) -> str:
    """Serialize payload deterministically (strict JSON, no NaN/Infinity)."""
    if not isinstance(payload, dict) or not payload:
        raise ValueError("Snapshot payload must be a non-empty dictionary.")
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def create_immutable_snapshot(
    session: Session,
    snapshot_id: str,
    organization_id: str,
    payload: dict[str, Any],
    schema_version: str = "v5.0",
) -> Snapshot:
    """Store partial imports as immutable drafts, preserving the existing draft entry point."""
    return _persist(session, snapshot_id, organization_id, payload, schema_version, "draft")


def create_validated_snapshot(session: Session, snapshot_id: str, organization_id: str, payload: dict) -> Snapshot:
    inputs = OptimizationInput.model_validate(payload)
    if inputs.organization_id != organization_id:
        raise ValueError("Snapshot organization mismatch")
    return _persist(session, snapshot_id, organization_id, inputs.canonical_payload(), inputs.schema_version, "validated")


def _persist(session, snapshot_id, organization_id, payload, schema_version, status):
    canonical = canonical_json(payload)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    snap = Snapshot(
        snapshot_id=snapshot_id,
        organization_id=organization_id,
        schema_version=schema_version,
        validation_status=status,
        content_sha256=digest,
        canonical_payload_json=canonical,
    )
    session.add(snap)
    session.commit()
    session.refresh(snap)
    return snap


def require_optimization_ready(snapshot: Snapshot) -> OptimizationInput:
    """Recheck immutable content and its scope at the consumption boundary."""
    if snapshot.validation_status != "validated":
        raise ValueError("Snapshot is a draft; complete optimization-input validation is required")
    raw = snapshot.canonical_payload_json
    if hashlib.sha256(raw.encode("utf-8")).hexdigest() != snapshot.content_sha256:
        raise ValueError("Snapshot hash mismatch")
    inputs = OptimizationInput.model_validate_json(raw)
    if (snapshot.schema_version != inputs.schema_version or snapshot.organization_id != inputs.organization_id
            or canonical_json(inputs.canonical_payload()) != raw):
        raise ValueError("Snapshot metadata or canonical payload mismatch")
    return inputs
