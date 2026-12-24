import uuid
from datetime import datetime, timezone

from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings

db_url = settings.database_url
# Neon/Supabase/Render provide postgres:// or postgresql:// URLs; SQLAlchemy 2.1+ defaults postgresql://
# to psycopg (v3), so normalize explicitly to psycopg2 to match requirements.txt.
if db_url.startswith("postgres://"):
    db_url = "postgresql+psycopg2://" + db_url[len("postgres://"):]
elif db_url.startswith("postgresql://"):
    db_url = "postgresql+psycopg2://" + db_url[len("postgresql://"):]

is_sqlite = db_url.startswith("sqlite")
connect_args = (
    {"check_same_thread": False}
    if is_sqlite
    else {
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
    }
)
engine_kwargs = {"connect_args": connect_args, "pool_pre_ping": not is_sqlite}
if not is_sqlite:
    engine_kwargs["pool_recycle"] = 180
    engine_kwargs["pool_size"] = 10
    engine_kwargs["max_overflow"] = 20
engine = create_engine(db_url, **engine_kwargs)

if is_sqlite:
    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        for pragma in ("foreign_keys=ON", "journal_mode=WAL", "busy_timeout=10000", "secure_delete=ON"):
            dbapi_conn.execute(f"PRAGMA {pragma}")

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    """Naive UTC, used everywhere so SQLite and PostgreSQL behave the same."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        try:
            db.close()
        except OperationalError:
            # Neon/NAT can drop an idle SSL socket during slow Drive/face work;
            # discard the dead connection cleanly instead of turning a finished request into 500.
            try:
                db.invalidate()
            except Exception:
                pass
