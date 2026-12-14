from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, declarative_base
from app.core.config import settings

# PostgreSQL only - SQLite is no longer supported
engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=300,
    pool_size=5,
    max_overflow=10,
    connect_args={"connect_timeout": 10},
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def _ensure_rls_after_create(_target, connection, **_kw) -> None:
    if connection.dialect.name == "postgresql":
        from app.slices.rls import ensure_rls_foundation

        ensure_rls_foundation(connection)


event.listen(Base.metadata, "after_create", _ensure_rls_after_create)


def get_db():
    from app.slices.rls import clear_rls_context

    db = SessionLocal()
    try:
        yield db
    finally:
        try:
            clear_rls_context(db)
        finally:
            db.close()
