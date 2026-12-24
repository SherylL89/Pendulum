"""Embeddings + vector search.

Vector store lives in VECTOR_DATABASE_URL (Supabase Postgres with pgvector) when set,
otherwise falls back to the main DB with brute-force cosine (works on SQLite for dev).

Embedding provider: Voyage AI (VOYAGE_API_KEY) → OpenAI (OPENAI_API_KEY) → deterministic
hash-based fallback so similarity search always functions in dev.
"""

import hashlib
import json
import math
import os
import re
from functools import lru_cache

import httpx
from sqlalchemy import create_engine, inspect, text

# Keyed by v2 product ID. The older product_embeddings table holds v1 IDs, which mean other products.
DIM = 256  # fallback dim; provider dims are projected/truncated to keep the schema stable


@lru_cache(maxsize=4)
def _engine_for(url: str):
    """Engines own a connection pool and must be created ONCE per URL.
    Creating one per call leaks connections and exhausts the database limit."""
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    kwargs = {} if url.startswith("sqlite") else {
        "pool_size": 2, "max_overflow": 1, "pool_recycle": 300,
        "pool_pre_ping": True, "pool_timeout": 10,
    }
    return create_engine(url, connect_args=connect_args, **kwargs)


def _vector_engine():
    """Reuse the main application engine when vectors live in the main database —
    a second pool against the same server doubles connection usage for nothing."""
    vector_url = os.environ.get("VECTOR_DATABASE_URL")
    if not vector_url:
        from db import DATABASE_URL, engine as main_engine

        return main_engine, DATABASE_URL.startswith("postgresql")
    return _engine_for(vector_url), vector_url.startswith("postgresql")


def embed_text(text_in: str) -> list[float]:
    v_key = os.environ.get("VOYAGE_API_KEY")
    o_key = os.environ.get("OPENAI_API_KEY")
    try:
        if v_key:
            r = httpx.post(
                "https://api.voyageai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {v_key}"},
                json={"model": "voyage-3-lite", "input": [text_in]},
                timeout=20,
            )
            vec = r.json()["data"][0]["embedding"]
            return _fit(vec)
        if o_key:
            r = httpx.post(
                "https://api.openai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {o_key}"},
                json={"model": "text-embedding-3-small", "input": text_in},
                timeout=20,
            )
            vec = r.json()["data"][0]["embedding"]
            return _fit(vec)
    except Exception:
        pass
    return _hash_embed(text_in)


def embed_texts(texts: list[str]) -> tuple[str, list[list[float]]]:
    """(model name, one vector per text). Unlike embed_text this raises when the provider
    fails: vectors of different models are not comparable, so they must not be mixed."""
    if key := os.environ.get("VOYAGE_API_KEY"):
        url, model = "https://api.voyageai.com/v1/embeddings", "voyage-3-lite"
    elif key := os.environ.get("OPENAI_API_KEY"):
        url, model = "https://api.openai.com/v1/embeddings", "text-embedding-3-small"
    else:
        return "hash", [_hash_embed(" ".join(re.findall(r"\w+", t))) for t in texts]
    r = httpx.post(url, headers={"Authorization": f"Bearer {key}"}, json={"model": model, "input": texts}, timeout=30)
    r.raise_for_status()
    rows = sorted(r.json()["data"], key=lambda d: d["index"])
    if len(rows) != len(texts):
        raise ValueError("The embedding provider returned an unexpected number of vectors")
    return model, [_fit(d["embedding"]) for d in rows]


def _fit(vec: list[float]) -> list[float]:
    return vec[:DIM] if len(vec) >= DIM else vec + [0.0] * (DIM - len(vec))


def _hash_embed(text_in: str) -> list[float]:
    """Deterministic pseudo-embedding: stable, similarity-preserving for token overlap."""
    vec = [0.0] * DIM
    for token in text_in.lower().split():
        h = int(hashlib.md5(token.encode()).hexdigest(), 16)
        vec[h % DIM] += 1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def product_text(p) -> str:
    return " ".join(filter(None, [p.title, p.vendor, p.normalized_category, p.normalized_subcategory,
                                  p.normalized_material, p.normalized_color, p.normalized_print]))


def ensure_schema():
    engine, is_pg = _vector_engine()
    if inspect(engine).has_table("product_v2_embeddings"):
        return  # a restricted API role may use the table but not run the DDL below
    with engine.begin() as conn:
        if is_pg:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            conn.execute(text(
                f"CREATE TABLE IF NOT EXISTS product_v2_embeddings (product_id INT PRIMARY KEY, embedding vector({DIM}))"
            ))
        else:
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS product_v2_embeddings (product_id INTEGER PRIMARY KEY, embedding TEXT)"
            ))


def upsert(product_id: int, vec: list[float]):
    engine, is_pg = _vector_engine()
    with engine.begin() as conn:
        if is_pg:
            conn.execute(text(
                "INSERT INTO product_v2_embeddings (product_id, embedding) VALUES (:id, :v) "
                "ON CONFLICT (product_id) DO UPDATE SET embedding = :v"
            ), {"id": product_id, "v": str(vec)})
        else:
            conn.execute(text(
                "INSERT OR REPLACE INTO product_v2_embeddings (product_id, embedding) VALUES (:id, :v)"
            ), {"id": product_id, "v": json.dumps(vec)})


def search(vec: list[float], limit: int = 9, exclude_id: int | None = None) -> list[int]:
    """Nearest product IDs. Empty until the table exists and products are embedded."""
    engine, is_pg = _vector_engine()
    if not inspect(engine).has_table("product_v2_embeddings"):
        return []
    with engine.begin() as conn:
        if is_pg:
            rows = conn.execute(text(
                "SELECT product_id FROM product_v2_embeddings "
                + ("WHERE product_id != :ex " if exclude_id else "")
                + "ORDER BY embedding <=> :v LIMIT :n"
            ), {"v": str(vec), "n": limit, **({"ex": exclude_id} if exclude_id else {})}).all()
            return [r[0] for r in rows]
        rows = conn.execute(text("SELECT product_id, embedding FROM product_v2_embeddings")).all()
    scored = []
    for pid, emb in rows:
        if pid == exclude_id:
            continue
        e = json.loads(emb)
        dot = sum(a * b for a, b in zip(vec, e))
        scored.append((dot, pid))
    scored.sort(reverse=True)
    return [pid for _, pid in scored[:limit]]


def backfill() -> int:
    """Embed every product. Repeat after collections to include new ones."""
    from db import SessionLocal
    from models import ProductV2

    ensure_schema()
    n = 0
    with SessionLocal() as db:
        for p in db.query(ProductV2).all():
            upsert(p.id, embed_text(product_text(p)))
            n += 1
    return n
