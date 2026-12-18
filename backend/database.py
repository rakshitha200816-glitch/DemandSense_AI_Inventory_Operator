"""SQLAlchemy database engine and session management."""
from pathlib import Path
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker, scoped_session

Base = declarative_base()

_engine = None
_session_factory = None
SessionLocal = None


def init_db(database_uri: str):
    """Initialize SQLAlchemy engine, create tables, and bind scoped session."""
    global _engine, _session_factory, SessionLocal

    if database_uri.startswith("sqlite:///") and not database_uri.endswith(":memory:"):
        db_path = Path(database_uri.replace("sqlite:///", ""))
        db_path.parent.mkdir(parents=True, exist_ok=True)

    connect_args = {"check_same_thread": False} if database_uri.startswith("sqlite") else {}
    _engine = create_engine(database_uri, connect_args=connect_args, future=True)

    if database_uri.startswith("sqlite"):
        @event.listens_for(_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    _session_factory = sessionmaker(bind=_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    SessionLocal = scoped_session(_session_factory)

    # Import models so metadata is registered before create_all
    from backend import models  # noqa: F401
    Base.metadata.create_all(bind=_engine)
    return _engine


def get_session():
    """Return the active scoped SQLAlchemy session."""
    if SessionLocal is None:
        raise RuntimeError("Database has not been initialized. Call init_db() first.")
    return SessionLocal()


def remove_session():
    """Remove scoped session at end of request/context."""
    if SessionLocal is not None:
        SessionLocal.remove()


def dispose_db():
    """Dispose SQLAlchemy engine and close pooled connections."""
    global _engine, _session_factory, SessionLocal
    if SessionLocal is not None:
        SessionLocal.remove()
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
    SessionLocal = None
