"""Wave 3 B02 integration tests: Alembic-only DB init, bulk snapshot immutability, org isolation, H23."""

from pathlib import Path

import pandas as pd
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from smogshift.core.contracts import WageProjection
from smogshift.database import Snapshot, create_session_factory, create_sqlite_engine
from smogshift.database.models import IndustryProfile, Organization, Worker, Worksite
from smogshift.services.imports import mapping_review_token, propose_column_mapping, load_tabular_file, validate_worker_import
from smogshift.services.snapshots import create_immutable_snapshot


def _upgrade_fresh_db(db_file: Path) -> None:
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")
    command.upgrade(cfg, "head")


def test_import_to_snapshot_and_bulk_immutability(tmp_path: Path) -> None:
    """Verify CSV import -> Alembic-initialized Snapshot persistence and bulk UPDATE/DELETE protection."""
    csv_path = tmp_path / "workers.csv"
    pd.DataFrame(
        [{"worker_id": "W01", "display_name": "Asha", "hourly_rate_paise": 15000, "baseline_pay_paise": 120000}]
    ).to_csv(csv_path, index=False)

    workers = _review_workers(load_tabular_file(csv_path), confirmed=True)

    db_file = tmp_path / "b02_int.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    SessionLocal = create_session_factory(engine)

    with SessionLocal() as session:
        session.add(IndustryProfile(industry_id="IND1", industry_name="Construction"))
        session.add(Organization(organization_id="ORG_A", organization_name="Org A", industry_id="IND1"))
        session.commit()
        snap = create_immutable_snapshot(session, "SNAP_A1", "ORG_A", {"workers": workers})

        with pytest.raises(IntegrityError):
            session.execute(text("UPDATE snapshots SET canonical_payload_json = '{}' WHERE snapshot_id = 'SNAP_A1'"))
        session.rollback()

        with pytest.raises(IntegrityError):
            session.execute(text("DELETE FROM snapshots WHERE snapshot_id = 'SNAP_A1'"))
        session.rollback()
        assert snap.content_sha256


def test_cross_organization_isolation_and_h23_owed_pay(tmp_path: Path) -> None:
    """Verify org_id scoped isolation and H23 owed-pay integer-paise invariant."""
    db_file = tmp_path / "b02_org.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    SessionLocal = create_session_factory(engine)

    with SessionLocal() as session:
        session.add_all(
            [
                IndustryProfile(industry_id="IND1", industry_name="Construction"),
                IndustryProfile(industry_id="IND2", industry_name="Delivery/Logistics"),
                Organization(organization_id="ORG_A", organization_name="Org A", industry_id="IND1"),
                Organization(organization_id="ORG_B", organization_name="Org B", industry_id="IND2"),
                Worksite(site_id="S_A", organization_id="ORG_A", site_name="Site A", latitude=28.6, longitude=77.2, jurisdiction_id="DELHI"),
                Worksite(site_id="S_B", organization_id="ORG_B", site_name="Site B", latitude=28.6, longitude=77.2, jurisdiction_id="DELHI"),
            ]
        )
        session.commit()
        session.add_all(
            [
                Worker(worker_id="W_A1", organization_id="ORG_A", display_name="Worker A", home_site_id="S_A"),
                Worker(worker_id="W_B1", organization_id="ORG_B", display_name="Worker B", home_site_id="S_B"),
            ]
        )
        session.commit()

        org_a_workers = session.scalars(select(Worker).where(Worker.organization_id == "ORG_A")).all()
        assert [w.worker_id for w in org_a_workers] == ["W_A1"]

    wp = WageProjection(worker_id="W_A1", baseline_pay_paise=120000, projected_pay_paise=100000, owed_pay_paise=100000)
    assert wp.owed_pay_paise >= 0
    assert wp.capped_baseline_preserved_paise == 100000
    assert wp.income_loss_paise == 20000


def _review_workers(df, *, confirmed=True):
    mapping = propose_column_mapping(list(df.columns))
    return validate_worker_import(df, confirmed=confirmed, mapping=mapping,
                                  review_token=mapping_review_token(list(df.columns), mapping))
