"""Phase B — AI enrichment for attributes no feed exposes structurally.

Style ("Hobo Bag", "Slip Dress"), material, and print pattern ("Leopard", "Checks")
are inferred from the product name + description in ONE batched Claude call per 20
products. Results are cached on the row (`enriched=1`) so this never re-runs for a
product. Optional vision pass resolves prints that text can't determine.

Keyword fallbacks keep every field populated when no API key is set.
"""

import base64
import json

import httpx

import ai
from db import SessionLocal
from models import Product

BATCH = 20

# Fallbacks so the dashboard is never empty without an API key.
STYLE_WORDS = [
    "Hobo", "Tote", "Clutch", "Crossbody", "Shoulder", "Envelope", "Bucket", "Satchel",
    "Slip", "Wrap", "Shirt", "Maxi", "Mini", "Midi", "Gown", "Shift", "Blazer",
    "Mule", "Sandal", "Boot", "Flat", "Slingback", "Sneaker", "Loafer", "Heel",
    "Cardigan", "Camisole", "Polo", "Tank", "Hoodie", "Sweatshirt",
]
PRINT_WORDS = {
    "Leopard": ["leopard", "cheetah", "animal"], "Checks": ["check", "gingham", "plaid", "tartan"],
    "Dots": ["dot", "polka", "spot"], "Stripes": ["stripe", "pinstripe", "striped"],
    "Floral": ["floral", "flower", "bloom", "rose", "daisy"], "Paisley": ["paisley"],
    "Snake": ["snake", "python", "croco", "crocodile"], "Metallic": ["metallic", "sequin", "glitter"],
}
MATERIAL_WORDS = [
    "Leather", "Suede", "Cotton", "Linen", "Silk", "Wool", "Cashmere", "Denim", "Velvet",
    "Satin", "Polyester", "Nylon", "Straw", "Raffia", "Knit", "Poplin", "Rayon", "Viscose",
]


def _fallback(p: Product) -> dict:
    text = f"{p.name} {(p.attrs or {}).get('description', '')} {p.subcategory}".lower()
    style = next((w for w in STYLE_WORDS if w.lower() in text), "")
    if style:
        noun = "Bag" if "bag" in (p.category or "").lower() or "bag" in text else ""
        style = f"{style} {noun}".strip()
    pattern = next((name for name, kws in PRINT_WORDS.items() if any(k in text for k in kws)), "Solid")
    material = p.material or next((m for m in MATERIAL_WORDS if m.lower() in text), "")
    return {"style": style or (p.subcategory or "Other"), "print": pattern, "material": material}


def _classify_batch(products: list[Product]) -> dict[int, dict]:
    """One Claude call for up to BATCH products. Returns {product_id: {...}}."""
    payload = [{
        "id": p.id, "name": p.name, "category": p.category,
        "subcategory": p.subcategory,
        "description": (p.attrs or {}).get("description", "")[:200],
    } for p in products]

    result = ai._ask_json(
        "You are a fashion product analyst. For each product infer: "
        "style (specific silhouette, e.g. 'Hobo Bag', 'Slip Dress', 'Ankle Boot'), "
        "print (one of: Solid, Stripes, Checks, Dots, Floral, Leopard, Snake, Paisley, Metallic, Other), "
        "material (primary fabric, e.g. 'Leather', 'Silk', 'Cotton'; empty string if unclear). "
        'Return JSON: {"results":[{"id":int,"style":str,"print":str,"material":str}]}\n\n'
        + json.dumps(payload)
    )
    if not result or "results" not in result:
        return {}
    return {r["id"]: r for r in result["results"] if isinstance(r, dict) and "id" in r}


def _classify_print_vision(p: Product) -> str | None:
    """Vision fallback for prints text can't resolve. One call, cached forever."""
    client = ai._client()
    if client is None or not p.image_url:
        return None
    try:
        data = httpx.get(p.image_url, timeout=15).content
        msg = client.messages.create(
            model=ai.MODEL,
            max_tokens=100,
            system="Reply with valid JSON only.",
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                             "data": base64.b64encode(data).decode()}},
                {"type": "text", "text": 'Identify the print/pattern of this garment. JSON: {"print":'
                 '"Solid|Stripes|Checks|Dots|Floral|Leopard|Snake|Paisley|Metallic|Other"}'},
            ]}],
        )
        text = msg.content[0].text.strip().strip("`").removeprefix("json").strip()
        return json.loads(text).get("print")
    except Exception:
        return None


def run(limit: int = 200, use_vision: bool = False) -> dict:
    """Enrich products that haven't been classified yet."""
    db = SessionLocal()
    try:
        pending = db.query(Product).filter(Product.enriched == 0).limit(limit).all()
        if not pending:
            return {"enriched": 0, "remaining": 0, "source": "none"}

        source = "claude" if ai._client() else "fallback"
        done = 0
        for i in range(0, len(pending), BATCH):
            chunk = pending[i:i + BATCH]
            classified = _classify_batch(chunk) if source == "claude" else {}
            for p in chunk:
                data = classified.get(p.id) or _fallback(p)
                p.style = (data.get("style") or "").strip()[:120]
                p.print_pattern = (data.get("print") or "Solid").strip()[:120]
                if not p.material:
                    p.material = (data.get("material") or "").strip()[:120]
                if use_vision and p.print_pattern in ("", "Other", "Unknown"):
                    vision = _classify_print_vision(p)
                    if vision:
                        p.print_pattern = vision[:120]
                p.enriched = 1
                done += 1
            db.commit()

        remaining = db.query(Product).filter(Product.enriched == 0).count()
        return {"enriched": done, "remaining": remaining, "source": source}
    finally:
        db.close()
