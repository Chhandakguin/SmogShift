"""Wave 1 targeted schema, FK integrity, WAL pragma, and fresh-DB Alembic migration tests."""

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from smogshift.database.models import Base, IndustryProfile, Organization, Worker
from smogshift.database.session import create_session_factory, create_sqlite_engine


def test_sqlite_wal_and_fk_pragmas(tmp_path: Path) -> None:
    """Verify SQLite WAL mode and foreign_keys=ON are enabled."""
    db_file = tmp_path / "test_wal.db"
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    with engine.connect() as conn:
        fk = conn.execute(text("PRAGMA foreign_keys")).scalar()
        jm = conn.execute(text("PRAGMA journal_mode")).scalar()
    assert fk == 1
    assert str(jm).lower() == "wal"


def test_fresh_alembic_migration_creates_all_tables(tmp_path: Path) -> None:
    """Verify Alembic 0001 upgrade creates all tables including normalized child tables."""
    db_file = tmp_path / "test_mig.db"
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")
    command.upgrade(cfg, "head")

    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    tables = set(inspect(engine).get_table_names())
    assert set(Base.metadata.tables.keys()).issubset(tables)
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []


def test_foreign_key_integrity_enforced(tmp_path: Path) -> None:
    """Verify inserting a Worker with non-existent org_id raises IntegrityError."""
    db_file = tmp_path / "test_fk.db"
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    SessionLocal = create_session_factory(engine)

    with SessionLocal() as session:
        session.add(
            Worker(
                worker_id="W01",
                organization_id="MISSING_ORG",
                display_name="Test",
                home_site_id="MISSING_SITE",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
