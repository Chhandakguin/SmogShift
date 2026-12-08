"""Immutable canonical JSON snapshots with SHA-256 content hashing (docs/DATABASE.md)."""

import hashlib
import json
from typing import Any

from sqlalchemy.orm import Session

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
    """Persist an immutable draft, never an optimization-ready input.

    B02 has no complete domain-input validator. Readiness is deliberately fail-closed;
    hashing partial import data does not certify constraints or source completeness.
    """
    canonical = canonical_json(payload)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    snap = Snapshot(
        snapshot_id=snapshot_id,
        organization_id=organization_id,
        schema_version=schema_version,
        validation_status="draft",
        content_sha256=digest,
        canonical_payload_json=canonical,
    )
    session.add(snap)
    session.commit()
    session.refresh(snap)
    return snap


def require_optimization_ready(snapshot: Snapshot) -> None:
    """Reject B02 drafts at the consumption boundary until domain validation exists."""
    raise ValueError("Snapshot is a draft; complete optimization-input validation is required")
