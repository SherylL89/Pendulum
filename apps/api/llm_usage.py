"""What model calls cost: a log of every call, and the global daily spend cap."""

import os
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select, text

from db import SessionLocal, tenant_context
from models import LlmCall

# USD per million input and output tokens, by model prefix.
PRICES = {
    "claude-opus-4-6": (Decimal(5), Decimal(25)),
    "claude-opus-4-5": (Decimal(5), Decimal(25)),
    "claude-sonnet-4": (Decimal(3), Decimal(15)),
    "claude-haiku-4-5": (Decimal(1), Decimal(5)),
}
UNKNOWN_PRICE = (Decimal(15), Decimal(75))   # an unlisted model is overestimated, not undercounted
CACHE_WRITE, CACHE_READ = Decimal("1.25"), Decimal("0.1")   # relative to the input price


def tokens(usage) -> dict[str, int]:
    def count(name):
        value = getattr(usage, name, 0)
        return value if isinstance(value, int) else 0
    return {
        "input_tokens": count("input_tokens"), "output_tokens": count("output_tokens"),
        "cache_read_tokens": count("cache_read_input_tokens"),
        "cache_write_tokens": count("cache_creation_input_tokens"),
    }


def cost(model: str, t: dict[str, int]) -> Decimal:
    price_in, price_out = next((p for prefix, p in PRICES.items() if model.startswith(prefix)), UNKNOWN_PRICE)
    total_in = t["input_tokens"] + CACHE_WRITE * t["cache_write_tokens"] + CACHE_READ * t["cache_read_tokens"]
    return (total_in * price_in + t["output_tokens"] * price_out) / 1_000_000


def record(purpose: str, model: str, usage, tenant_id: int | None = None, report_id: int | None = None) -> Decimal:
    """Log one call and return its cost. Never raises: the reply has already been paid for."""
    t = tokens(usage)
    usd = cost(model, t)
    tenant_id = tenant_context.get() if tenant_id is None else tenant_id
    print(f"INFO: llm call purpose={purpose} tenant={tenant_id} model={model} cost_usd={usd:.6f} "
          + " ".join(f"{k}={v}" for k, v in t.items()))
    try:
        with SessionLocal(tenant_id=tenant_id) as db:
            db.add(LlmCall(tenant_id=tenant_id, report_id=report_id, purpose=purpose, model=model, cost=usd, **t))
            db.commit()
    except Exception as e:
        print(f"ERROR: llm call was not logged, so it is missing from the daily spend: {type(e).__name__}: {e}")
    return usd


def daily_cap() -> Decimal:
    return Decimal(os.environ.get("LLM_DAILY_SPEND_CAP_USD") or "20")


def spent_today() -> Decimal:
    """All tenants, since midnight UTC."""
    midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    with SessionLocal() as db:
        if db.get_bind().dialect.name == "postgresql":
            return db.scalar(text("SELECT llm_spend_since(:since)"), {"since": midnight})
        # SQLite stores created_at as naive UTC text
        return db.scalar(select(func.coalesce(func.sum(LlmCall.cost), 0))
                         .where(LlmCall.created_at >= midnight.replace(tzinfo=None)))


def over_cap() -> bool:
    """Checked before each call, so concurrent calls can overshoot by what they cost."""
    try:
        return spent_today() >= daily_cap()
    except Exception as e:
        print(f"ERROR: daily model spend could not be checked, so model calls are blocked: {type(e).__name__}: {e}")
        return True
