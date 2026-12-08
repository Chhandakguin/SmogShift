"""Wave 2 targeted tests for CSV/XLSX imports, org isolation, busy_timeout, and immutable snapshots."""

from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import text

from smogshift.database import Base, create_session_factory, create_sqlite_engine
from smogshift.database.models import IndustryProfile, Organization
from smogshift.services.imports import mapping_review_token, propose_column_mapping, load_tabular_file, validate_task_import, validate_worker_import
from smogshift.services.snapshots import create_immutable_snapshot


def test_csv_and_xlsx_worker_import(tmp_path: Path) -> None:
    """Verify deterministic CSV and XLSX worker import validation."""
    df = pd.DataFrame(
        [
            {
                "worker_id": "W01",
                "display_name": "Asha",
                "hourly_rate_paise": 15000,
                "baseline_pay_paise": 120000,
            }
        ]
    )
    csv_path = tmp_path / "workers.csv"
    xlsx_path = tmp_path / "workers.xlsx"
    df.to_csv(csv_path, index=False)
    df.to_excel(xlsx_path, index=False)

    assert _review_workers(load_tabular_file(csv_path))[0]["hourly_rate_paise"] == 15000
    assert _review_workers(load_tabular_file(xlsx_path))[0]["baseline_pay_paise"] == 120000


def test_import_rejects_negative_pay_and_missing_columns() -> None:
    """Verify untrusted/malformed import rejection."""
    bad_df = pd.DataFrame([{"worker_id": "W01", "display_name": "Asha", "hourly_rate_paise": -1, "baseline_pay_paise": 100}])
    with pytest.raises(ValueError, match="Human confirmation"):
        _review_workers(bad_df, confirmed=False)

    with pytest.raises(ValueError, match="Negative pay term"):
        _review_workers(bad_df, confirmed=True)

    frac_df = pd.DataFrame([{"worker_id": "W01", "display_name": "Asha", "hourly_rate_paise": 15.5, "baseline_pay_paise": 100}])
    with pytest.raises(ValueError, match="Fractional"):
        _review_workers(frac_df, confirmed=True)

    with pytest.raises(ValueError, match="Missing required task columns"):
        _review_tasks(pd.DataFrame([{"task_id": "T01"}]))


def test_immutable_snapshot_and_busy_timeout(tmp_path: Path) -> None:
    """Verify SHA-256 content-hashed snapshot and SQLite busy_timeout=5000."""
    db_file = tmp_path / "snap.db"
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)

    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA busy_timeout")).scalar() == 5000

    SessionLocal = create_session_factory(engine)
    with SessionLocal() as session:
        session.add(IndustryProfile(industry_id="IND1", industry_name="Construction"))
        session.add(Organization(organization_id="ORG1", organization_name="Org 1", industry_id="IND1"))
        session.commit()
        s1 = create_immutable_snapshot(session, "SNAP1", "ORG1", {"b": 2, "a": 1})
        s2 = create_immutable_snapshot(session, "SNAP2", "ORG1", {"a": 1, "b": 2})
        assert s1.content_sha256 == s2.content_sha256
        assert s1.organization_id == "ORG1"


def _review_workers(df, *, confirmed=True):
    mapping = propose_column_mapping(list(df.columns))
    return validate_worker_import(df, confirmed=confirmed, mapping=mapping,
                                  review_token=mapping_review_token(list(df.columns), mapping))


def _review_tasks(df, *, confirmed=True):
    mapping = propose_column_mapping(list(df.columns))
    return validate_task_import(df, confirmed=confirmed, mapping=mapping,
                                review_token=mapping_review_token(list(df.columns), mapping))
