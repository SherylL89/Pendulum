"""Phase B — AI enrichment for attributes no feed exposes cleanly.

Fashion feeds are messy in predictable ways:
  • Colorways are marketing names ("Tangelo", "Deep Pasture", "Pinot") that no
    word list can resolve, mixed in with print names ("Superbloom") that aren't
    colors at all. We normalise to a base colour family.
  • Subcategory is only published by some brands; others leave it blank, which
    would otherwise dump half the catalogue into an "Other" bucket.
  • Style and print pattern are never structured anywhere.

All of it is inferred in ONE batched Claude call per 20 products and cached on
the row (`enriched=1`), so it never re-runs for a product unless forced.
"""

import base64
import json
import re

import httpx

import ai
from db import SessionLocal
from models import Product

BATCH = 20

COLOR_FAMILIES = [
    "Black", "White", "Beige", "Brown", "Grey", "Red", "Pink", "Orange",
    "Yellow", "Green", "Blue", "Purple", "Metallic", "Multi",
]
PRINTS = ["Solid", "Stripes", "Checks", "Dots", "Floral", "Leopard", "Snake", "Paisley", "Metallic", "Other"]

# Fallbacks so the dashboard is never empty without an API key.
STYLE_WORDS = [
    "Hobo", "Tote", "Clutch", "Crossbody", "Shoulder", "Envelope", "Bucket", "Satchel",
    "Slip", "Wrap", "Shirt", "Maxi", "Mini", "Midi", "Gown", "Shift", "Blazer",
    "Mule", "Sandal", "Boot", "Flat", "Slingback", "Sneaker", "Loafer", "Heel",
    "Cardigan", "Camisole", "Polo", "Tank", "Hoodie", "Sweatshirt", "Skirt", "Jean",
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
    "Mesh", "Organza", "Tweed", "Jersey",
]
# Only the unambiguous ones; poetic names are left to the model.
COLOR_WORDS = {
    "Black": ["black", "noir", "onyx"], "White": ["white", "ivory", "cream", "pearl", "chalk"],
    "Beige": ["beige", "sand", "oat", "ecru", "butter", "straw", "nude", "taupe"],
    "Brown": ["brown", "tan", "camel", "chocolate", "cognac", "espresso", "khaki", "cumin"],
    "Grey": ["grey", "gray", "charcoal", "slate", "dove"],
    "Red": ["red", "crimson", "burgundy", "wine", "cherry", "scarlet", "pinot"],
    "Pink": ["pink", "blush", "rose", "fuchsia"], "Orange": ["orange", "rust", "terracotta", "tangelo", "apricot"],
    "Yellow": ["yellow", "mustard", "lemon", "gold"], "Green": ["green", "olive", "sage", "emerald", "pasture", "moss"],
    "Blue": ["blue", "navy", "indigo", "cobalt", "denim", "coastal", "tidal"],
    "Purple": ["purple", "violet", "lilac", "lavender", "plum"],
    "Metallic": ["metallic", "silver", "chrome", "bronze"],
}


def _has_word(text: str, word: str) -> bool:
    """Whole-word match. Substring matching mis-reads 'Tangelo' as 'tan' -> Brown."""
    return re.search(rf"\b{re.escape(word)}\b", text) is not None


def _fallback_subcategory(p: Product) -> str:
    """Derive something better than 'Other' from the category and name."""
    if p.subcategory and p.subcategory.lower() not in ("other", "clothing", "unknown"):
        return p.subcategory
    name = p.name.lower()
    for word in STYLE_WORDS:
        if _has_word(name, word.lower()):
            tail = (p.category or "").split("-")[-1].strip()
            return f"{word} {tail}".strip() if tail and word.lower() not in tail.lower() else word
    tail = (p.category or "").split("-")[-1].strip()
    if tail:
        return tail if tail.endswith("s") else f"{tail}s"
    return ""


def _fallback(p: Product) -> dict:
    raw_colors = (p.attrs or {}).get("colors", []) or []
    text = f"{p.name} {(p.attrs or {}).get('description', '')} {p.subcategory}".lower()
    colour_text = (" ".join(raw_colors) + " " + p.name).lower()

    style = next((w for w in STYLE_WORDS if _has_word(text, w.lower())), "")
    if style:
        noun = "Bag" if "bag" in (p.category or "").lower() else ""
        style = f"{style} {noun}".strip()

    family = next((fam for fam, kws in COLOR_WORDS.items()
                   if any(_has_word(colour_text, k) for k in kws)), "")
    pattern = next((n for n, kws in PRINT_WORDS.items()
                    if any(k in text for k in kws)), "Solid")
    material = p.material or next((m for m in MATERIAL_WORDS if _has_word(text, m.lower())), "")
    return {
        "style": style or _fallback_subcategory(p) or "Other",
        "print": pattern,
        "material": material,
        "color_family": family,
        "subcategory": _fallback_subcategory(p),
    }


def _classify_batch(products: list[Product]) -> dict[int, dict]:
    """One Claude call for up to BATCH products. Returns {product_id: {...}}."""
    payload = [{
        "id": p.id,
        "name": p.name,
        "category": p.category,
        "feed_subcategory": p.subcategory,
        "raw_colors": (p.attrs or {}).get("colors", []),
        "description": (p.attrs or {}).get("description", "")[:200],
    } for p in products]

    result = ai._ask_json(
        "You are a fashion product analyst normalising messy retailer catalogue data.\n"
        "For each product return:\n"
        "- subcategory: specific product type (e.g. 'Shoulder Bags', 'Midi Dresses', 'Knitwear'). "
        "Use feed_subcategory when it is specific; otherwise infer from the name. Never return 'Other'.\n"
        "- style: silhouette (e.g. 'Hobo Bag', 'Slip Dress', 'Ankle Boot').\n"
        f"- print: one of {PRINTS}.\n"
        "- material: primary fabric (e.g. 'Leather', 'Silk'); empty string if unclear.\n"
        f"- color_family: map raw_colors/name to ONE of {COLOR_FAMILIES}. "
        "raw_colors are often marketing names ('Tangelo'->Orange, 'Deep Pasture'->Green, 'Pinot'->Red). "
        "If the value is a PRINT or COLLECTION name rather than a colour (e.g. 'Superbloom', 'Villa Plaid'), "
        "infer the colour from the name/description instead, or return an empty string.\n"
        'Return JSON: {"results":[{"id":int,"subcategory":str,"style":str,"print":str,'
        '"material":str,"color_family":str}]}\n\n' + json.dumps(payload)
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
                {"type": "text", "text": 'Identify the print/pattern of this garment. JSON: {"print":"'
                 + "|".join(PRINTS) + '"}'},
            ]}],
        )
        text = msg.content[0].text.strip().strip("`").removeprefix("json").strip()
        return json.loads(text).get("print")
    except Exception:
        return None


def run(limit: int = 300, use_vision: bool = False, force: bool = False) -> dict:
    """Enrich products. `force=True` re-runs classification for already-enriched rows
    (use after changing the classification logic)."""
    db = SessionLocal()
    try:
        q = db.query(Product)
        if not force:
            q = q.filter(Product.enriched == 0)
        pending = q.limit(limit).all()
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
                p.color_family = (data.get("color_family") or "").strip()[:40]
                sub = (data.get("subcategory") or "").strip()
                if sub and sub.lower() not in ("other", "unknown", ""):
                    p.subcategory = sub[:120]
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
