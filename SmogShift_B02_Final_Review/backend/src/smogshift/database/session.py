"""SQLite session and engine configuration with WAL mode and foreign-key enforcement."""

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker


def create_sqlite_engine(db_url: str = "sqlite:///smogshift.db") -> Engine:
    """Create SQLAlchemy engine configured for SQLite WAL mode and FK integrity."""
    engine = create_engine(db_url, future=True)

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn, _connection_record) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a bound sessionmaker."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
