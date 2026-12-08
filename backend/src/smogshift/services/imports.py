"""Deterministic CSV/XLSX import mapping, human confirmation, and validation (docs/FLOWS.md, docs/SECURITY.md)."""

from pathlib import Path
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
import re
import hashlib
import json

import pandas as pd

REQUIRED_WORKER_COLUMNS = {"worker_id", "display_name", "hourly_rate_paise", "baseline_pay_paise"}
REQUIRED_TASK_COLUMNS = {"task_id", "task_name", "duration_minutes", "required_workers"}

COLUMN_ALIASES: dict[str, str] = {
    "id": "worker_id",
    "emp_id": "worker_id",
    "name": "display_name",
    "hourly_paise": "hourly_rate_paise",
    "baseline_paise": "baseline_pay_paise",
    "duration": "duration_minutes",
    "workers": "required_workers",
}


def load_tabular_file(file_path: Path) -> pd.DataFrame:
    """Load CSV or XLSX file deterministically."""
    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(file_path)
    if suffix in {".xlsx", ".xls"}:
        return pd.read_excel(file_path)
    raise ValueError(f"Unsupported import format: {suffix}")


def propose_column_mapping(columns: list[str], *, kind: str | None = None) -> dict[str, str]:
    """Prefer exact aliases; leave uncertain fuzzy matches for explicit manual mapping."""
    vocabulary = {key: key for key in REQUIRED_TASK_COLUMNS | REQUIRED_WORKER_COLUMNS}
    vocabulary.update(COLUMN_ALIASES)
    if kind is not None:
        if kind not in {"task", "worker"}:
            raise ValueError("Unknown import kind")
        targets = REQUIRED_WORKER_COLUMNS if kind == "worker" else REQUIRED_TASK_COLUMNS
        if kind == "task":
            vocabulary.update(id="task_id", name="task_name")
        vocabulary = {key: target for key, target in vocabulary.items() if target in targets}
    proposals = {}
    for col in columns:
        normalized = re.sub(r"[^a-z0-9]+", "_", col.strip().lower()).strip("_")
        if normalized in vocabulary:
            proposals[col] = vocabulary[normalized]
            continue
        scores = {}
        for alias, target in vocabulary.items():
            similarity = SequenceMatcher(None, normalized, alias, autojunk=False).ratio()
            scores[target] = max(scores.get(target, 0), similarity)
        ranked = sorted(scores, key=lambda target: (-scores[target], target))
        first, second = ranked[:2]
        # Suggest a unique near match only. A reviewer may explicitly edit any proposal.
        proposals[col] = first if scores[first] >= 0.82 and scores[first] - scores[second] >= 0.08 else col.strip()
    return proposals


def mapping_review_token(columns: list[str], mapping: dict[str, str]) -> str:
    """Bind human review to the exact ordered source columns and selected mapping."""
    if len(columns) != len(set(columns)) or set(mapping) != set(columns):
        raise ValueError("Ambiguous or incomplete source mapping")
    if len(set(mapping.values())) != len(mapping) or any(not v for v in mapping.values()):
        raise ValueError("Ambiguous target mapping")
    return hashlib.sha256(json.dumps([columns, mapping], sort_keys=True).encode()).hexdigest()


def _reviewed_frame(
    df: pd.DataFrame, confirmed: bool, mapping: dict[str, str] | None, review_token: str | None,
) -> pd.DataFrame:
    if confirmed is not True:
        raise ValueError("Human confirmation of column mapping is required before import.")
    if mapping is None or review_token is None:
        raise ValueError("Reviewed mapping and review token are required")
    if mapping_review_token(list(df.columns), mapping) != review_token:
        raise ValueError("Reviewed mapping has changed")
    return df.rename(columns=mapping)


def _require_int(value: object, field_name: str) -> int:
    try:
        number = Decimal(str(value))
        if isinstance(value, bool) or not number.is_finite() or number != number.to_integral_value():
            raise ValueError()
        if not -(2**63) <= number < 2**63:
            raise ValueError()
        return int(number)
    except (InvalidOperation, TypeError, ValueError, OverflowError):
        raise ValueError(f"Fractional or invalid integer for {field_name}: {value}") from None


def validate_worker_import(df: pd.DataFrame, *, confirmed: bool = False, mapping: dict[str, str] | None = None, review_token: str | None = None) -> list[dict[str, object]]:
    """Validate and normalize worker rows to integer paise after human confirmation."""
    mapped_df = _reviewed_frame(df, confirmed, mapping, review_token)
    missing = REQUIRED_WORKER_COLUMNS - set(mapped_df.columns)
    if missing:
        raise ValueError(f"Missing required worker columns: {sorted(missing)}")

    seen_ids: set[str] = set()
    records: list[dict[str, object]] = []
    for row in mapped_df.to_dict(orient="records"):
        wid = str(row["worker_id"]).strip()
        if not wid or wid.lower() == "nan":
            raise ValueError("Missing worker_id")
        if wid in seen_ids:
            raise ValueError(f"Duplicate worker_id: {wid}")
        seen_ids.add(wid)

        hourly = _require_int(row["hourly_rate_paise"], "hourly_rate_paise")
        baseline = _require_int(row["baseline_pay_paise"], "baseline_pay_paise")
        if hourly < 0 or baseline < 0:
            raise ValueError(f"Negative pay term for worker {wid}")

        records.append(
            {
                "worker_id": wid,
                "display_name": str(row["display_name"]).strip(),
                "hourly_rate_paise": hourly,
                "baseline_pay_paise": baseline,
            }
        )
    return records


def validate_task_import(df: pd.DataFrame, *, confirmed: bool = False, mapping: dict[str, str] | None = None, review_token: str | None = None) -> list[dict[str, object]]:
    """Validate and normalize task rows after human confirmation."""
    mapped_df = _reviewed_frame(df, confirmed, mapping, review_token)
    missing = REQUIRED_TASK_COLUMNS - set(mapped_df.columns)
    if missing:
        raise ValueError(f"Missing required task columns: {sorted(missing)}")

    seen_ids: set[str] = set()
    records: list[dict[str, object]] = []
    for row in mapped_df.to_dict(orient="records"):
        tid = str(row["task_id"]).strip()
        if not tid or tid.lower() == "nan":
            raise ValueError("Missing task_id")
        if tid in seen_ids:
            raise ValueError(f"Duplicate task_id: {tid}")
        seen_ids.add(tid)

        duration = _require_int(row["duration_minutes"], "duration_minutes")
        workers = _require_int(row["required_workers"], "required_workers")
        if duration <= 0 or workers <= 0:
            raise ValueError(f"Invalid duration/workers for task {tid}")

        records.append(
            {
                "task_id": tid,
                "task_name": str(row["task_name"]).strip(),
                "duration_minutes": duration,
                "required_workers": workers,
            }
        )
    return records
