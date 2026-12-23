import os
from contextvars import ContextVar

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker, with_loader_criteria

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./pendulum.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

# Pooling matters on hosted Postgres (Supabase/RDS): connection limits are low and
# poolers drop idle sockets. pool_pre_ping avoids handing out dead connections.
# Deliberately small: this workload is a handful of users plus one scrape job, and
# hosted Postgres connection limits are the binding constraint. A short timeout makes
# connection problems fail fast and visibly instead of hanging the request.
pool_kwargs = {} if DATABASE_URL.startswith("sqlite") else {
    "pool_size": 3,
    "max_overflow": 2,
    "pool_recycle": 300,
    "pool_pre_ping": True,
    "pool_timeout": 10,
}

engine = create_engine(DATABASE_URL, connect_args=connect_args, **pool_kwargs)
_sessions = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


tenant_context = ContextVar("tenant_id", default=None)


def SessionLocal(*, tenant_id=None):
    """Capture scope once, including for sessions opened by downstream services."""
    if tenant_id is None:
        tenant_id = tenant_context.get()
    return _sessions(info={"tenant_id": tenant_id})


@event.listens_for(_sessions, "after_begin")
def set_scope(session, transaction, connection):
    tenant_id = session.info["tenant_id"]
    if connection.dialect.name == "postgresql" and tenant_id is not None:
        connection.execute(text("SELECT set_config('app.tenant_id', :tid, true)"),
                           {"tid": str(tenant_id)})


@event.listens_for(_sessions, "do_orm_execute")
def scope_queries(state):
    from models import Tenant, TenantOwned

    if state.is_orm_statement and (state.is_select or state.is_update or state.is_delete):
        tid = state.session.info["tenant_id"]
        state.statement = state.statement.options(
            with_loader_criteria(TenantOwned, lambda row: row.tenant_id == tid, include_aliases=True),
            with_loader_criteria(Tenant, lambda row: row.id == tid, include_aliases=True),
        )


@event.listens_for(_sessions, "before_flush")
def scope_writes(session, flush_context, instances):
    from models import TenantOwned

    tid = session.info["tenant_id"]
    for row in session.new | session.dirty | session.deleted:
        if isinstance(row, TenantOwned):
            if tid is None or row.tenant_id not in (None, tid):
                raise ValueError("Missing or mismatched tenant")
            row.tenant_id = tid
