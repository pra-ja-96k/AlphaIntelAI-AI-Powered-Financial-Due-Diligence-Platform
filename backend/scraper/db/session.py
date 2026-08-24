from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from settings import get_settings

_engine = None
SessionLocal = None

_BACKEND_ROOT = Path(__file__).resolve().parents[2]


def get_engine():
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_engine(settings.db.url, pool_pre_ping=True)
    return _engine


def get_session_factory():
    global SessionLocal
    if SessionLocal is None:
        SessionLocal = sessionmaker(bind=get_engine(), autoflush=False, autocommit=False)
    return SessionLocal


def run_migrations() -> None:
    """Apply pending Alembic migrations (replaces create_all / raw ALTER TABLE)."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(_BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND_ROOT / "alembic"))
    command.upgrade(cfg, "head")


def init_db() -> None:
    """Bring schema to Alembic head.

    Prefer running explicitly:
      cd backend && alembic upgrade head
    """
    run_migrations()


def get_db_session():
    factory = get_session_factory()
    session = factory()
    try:
        yield session
    finally:
        session.close()
