"""Database engine and session factory. The only module that reads DATABASE_URL."""
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


# hide_parameters keeps guest data out of logged SQL errors
engine = create_engine(get_settings().database_url, pool_size=20, max_overflow=30, pool_timeout=10,
                       pool_pre_ping=True, hide_parameters=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope():
    """One unit of work: commit on success, roll back on error."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db():
    """FastAPI dependency."""
    with session_scope() as session:
        yield session
