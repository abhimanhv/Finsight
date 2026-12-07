import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import declarative_base, sessionmaker

# Load .env file from backend root if present
env_path = Path(__file__).resolve().parent.parent / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path, override=True)
else:
    load_dotenv(override=True)


def normalize_database_url(url: str) -> str:
    """
    Normalize standard PostgreSQL URLs (e.g. postgres:// or postgresql:// from
    Render, Neon, or Supabase) to use SQLAlchemy's psycopg3 driver.
    """
    trimmed = url.strip()
    if trimmed.startswith("postgres://"):
        return "postgresql+psycopg://" + trimmed[len("postgres://"):]
    if trimmed.startswith("postgresql://"):
        return "postgresql+psycopg://" + trimmed[len("postgresql://"):]
    return trimmed


def get_database_url():
    """
    Construct the PostgreSQL connection URL from environment variables.
    Defaults to localhost:5432/postgres using the psycopg driver.
    Uses URL.create() to properly escape special characters in credentials.
    """
    db_url = os.getenv("DATABASE_URL")
    if db_url:
        return normalize_database_url(db_url)

    user = os.getenv("DB_USER", "postgres")
    password = os.getenv("DB_PASSWORD", "")
    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv("DB_PORT", "5432")
    name = os.getenv("DB_NAME", "postgres")

    return URL.create(
        drivername="postgresql+psycopg",
        username=user,
        password=password,
        host=host,
        port=int(port) if port else 5432,
        database=name,
    )


def create_db_engine(url: str | URL | None = None):
    """
    Create a SQLAlchemy engine with connection timeout and pre-ping verification.
    """
    target_url = url or get_database_url()
    if isinstance(target_url, str):
        target_url = normalize_database_url(target_url)
    return create_engine(
        target_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 10},
    )


# Standard engine and sessionmaker for application database access
engine = create_db_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """FastAPI dependency for database session lifecycle management."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db_connection() -> bool:
    """
    Perform a lightweight connectivity check ('SELECT 1') against the configured database.
    Returns True if reachable, False on any failure.
    Suppresses internal exceptions to prevent credential leakage.
    """
    try:
        test_engine = create_db_engine()
        with test_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        test_engine.dispose()
        return True
    except Exception:
        return False
