import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./pendulum.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

# Pooling matters on hosted Postgres (Supabase/RDS): connection limits are low and
# poolers drop idle sockets. pool_pre_ping avoids handing out dead connections.
pool_kwargs = {} if DATABASE_URL.startswith("sqlite") else {
    "pool_size": 5,
    "max_overflow": 5,
    "pool_recycle": 300,
    "pool_pre_ping": True,
    "pool_timeout": 30,
}

engine = create_engine(DATABASE_URL, connect_args=connect_args, **pool_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
