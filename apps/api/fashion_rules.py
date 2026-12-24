"""Pure, offline garment classification for ProductV2 or an equivalent selected row."""
import json
import re
from pathlib import Path
from functools import lru_cache

VOCAB = json.loads(Path(__file__).with_name("fashion_data").joinpath("vocabulary.json").read_text())

# Shopify suffix after aa-1-, Fashionpedia category, search aliases (singular stems).
GARMENTS = {
    "Dress": ("4", 10, "dress|gown|sundress|shirtdress"),
    "Skirt": ("15", 8, "skirt"),
    "Jeans": ("12-4", 6, "jean"),
    "Joggers": ("12-7", 6, "jogger"),
    "Leggings": ("12-8", 6, "legging"),
    "Trousers": ("12", 6, "pant|trouser|chino"),
    "Shorts": ("14", 7, "shorts"),
    "Blouse": ("13-1", 0, "blouse"),
    "Cardigan": ("13-3", 3, "cardigan"),
    "Hoodie": ("13-13", 1, "hoodie|hoody"),
    "Shirt": ("13-7", 0, "shirt"),
    "Sweater": ("13-12", 2, "sweater|jumper|pullover"),
    "Sweatshirt": ("13-14", 1, "sweatshirt"),
    "T-shirt": ("13-8", 1, "t shirt|tshirt|tee"),
    "Tank": ("13-9", 1, "tank top|tank"),
    "Top": ("13", 1, "top|cami|camisole"),
    "Coat": ("10-2", 9, "coat|overcoat|parka|raincoat|trench"),
    "Jacket": ("10-2", 4, "jacket|windbreaker|bomber"),
    "Blazer": ("10-2-18", 4, "blazer"),
    "Vest": ("10-6", 5, "vest|waistcoat"),
    "Jumpsuit": ("9", 11, "jumpsuit"),
    "Socks": ("18", 22, "sock"),
}
# Each rule lists synonymous phrases and an optional Fashionpedia attribute ID.
# None identifies local vocabulary. Only one unambiguous value per dimension.
RULES = {
    "Length": {"mini": 149, "midi": 153, "maxi": 154, "cropped|crop": None},
    "Fit": {"oversized|oversize": 138, "regular fit": 136, "loose fit|relaxed": 137,
            "tight fit": 135, "slim fit|slim": None, "baggy": 131},
    "Rise": {"high waist|high waisted|high rise": 141, "low waist|low rise|low waisted": 143},
    "Cut": {"straight leg|straight": 128, "wide leg|wide legged": 132, "bootcut|boot cut": 125,
            "flared|flare": 118, "skinny": None},
    "Neck": {"crew neck|crewneck": 181, "v neck|vneck": 183, "scoop neck": 190,
             "square neck|square neckline": 191, "halter|halterneck": 194, "turtleneck|turtle neck": 198},
    "Sleeve": {"sleeveless": 156, "short sleeve|short sleeved": 157, "long sleeve|long sleeved": None},
    "Detail": {"pleated|pleat": 304, "ruched": 302, "quilted": 303, "tiered": 307,
               "cut out|cutout": 308, "puff sleeve|puff sleeves": 209, "ribbed|rib knit": None},
    "Closure": {"single breasted": 225, "double breasted": 226, "zip up": 229},
    "Pattern": {"striped|stripe|stripes|pinstripe": 328, "floral|flower print": 325, "solid|plain": 317,
                "checked|check|checks|plaid|gingham": 322, "leopard": 333, "polka dot|polka dots|dots": 323,
                "paisley": 327, "snake|snakeskin": 334},
    "Material": {x: None for x in (
        "cotton linen wool silk cashmere denim polyester nylon viscose rayon leather satin velvet suede "
        "modal lyocell poplin knit mesh organza tweed jersey lace chiffon"
    ).split()},
    "Color": {x: None for x in "black white ivory cream beige tan brown grey|gray navy blue green red orange yellow pink purple".split()},
    "Audience": {"men|mens": None, "women|womens": None, "kids|children|baby|boys|girls": None},
}
STYLES = {
    "Dress": {"wrap": 96, "slip": 98, "bodycon": 106, "a line": 129},
    "Skirt": {"pencil": 127, "a line": 129},
    "Jacket": {"puffer": 19, "bomber": 22},
    "Coat": {"trench": 81},
    "Trousers": {"cargo": 40},
}
FIELDS = ("title", "raw_category", "normalized_subcategory", "normalized_category")
EXTRA = {"Material": "normalized_material", "Pattern": "normalized_print", "Color": "normalized_color"}
BOTTOMS = {"Trousers", "Jeans", "Joggers", "Leggings", "Shorts", "Skirt"}
TROUSERS = BOTTOMS - {"Skirt", "Shorts"}


def _text(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


_KINDS = {word: kind for kind, (_, _, aliases) in GARMENTS.items() for word in aliases.split("|")}
_KIND = re.compile(r"\b(" + "|".join(_KINDS) + r")(?:es|s)?\b")
_EXCLUDE = re.compile(
    r"\b(?:bags?|shoes?|boots?|belts?|scarves|earrings?|necklaces?|sandals?|sets?|gift cards?|"
    r"sneakers?|hats?|covers?|bikinis?|swim|swimwear|bras?|totes?|handbags?|heels?|jewelry)\b")


def _compile(group):
    return [(words.split("|")[0], aid, re.compile(r"\b(?:" + words + r")\b"))
            for words, aid in group.items()]


_FEATURES = {k: _compile(v) for k, v in RULES.items()}
_STYLES = {k: _compile(v) for k, v in STYLES.items()}


def classify(product):
    """Return None for unsupported products, else a JSON-ready evidence record."""
    return _profile(tuple(getattr(product, f, None) for f in (*FIELDS, *EXTRA.values())))


@lru_cache(maxsize=32768)
def _profile(inputs):
    # Read-only classification only. Never cache eligibility, tenant rows or prices.
    fields = dict(zip((*FIELDS, *EXTRA.values()), map(_text, inputs)))
    if any(_EXCLUDE.search(fields[f]) for f in ("title", "raw_category", "normalized_category")):
        return None
    for field in FIELDS:
        hits = _KIND.findall(fields[field])
        if hits:
            kind = _KINDS[hits[-1]]  # e.g. shirt dress vs dress shirt
            break
    else:
        return None

    shop, category, _ = GARMENTS[kind]
    gid = "aa-1-" + shop
    attrs = {}
    groups = dict(_FEATURES)
    if kind in _STYLES:
        groups["Style"] = _STYLES[kind]
    for key, rules in groups.items():
        if (key == "Rise" and kind not in BOTTOMS) or (key == "Cut" and kind not in TROUSERS):
            continue
        if key in ("Sleeve", "Neck") and kind in BOTTOMS | {"Socks"}:
            continue
        for name in (*FIELDS, EXTRA.get(key)):
            if not name or not fields[name]:
                continue
            if key == "Material" and re.search(r"\b(?:faux|vegan|synthetic|imitation) leather\b", fields[name]):
                attrs[key] = {"value": "faux leather", "field": name, "attribute_id": None, "term": None}
                break
            matches = [(value, aid) for value, aid, regex in rules if regex.search(fields[name])]
            if not matches:
                continue
            if len(matches) == 1:
                value, aid = matches[0]
                attrs[key] = {"value": value, "field": name, "attribute_id": aid,
                              "term": VOCAB["attributes"][str(aid)] if aid is not None else None}
            break
    return {"kind": kind, "field": field, "shopify": gid, "path": VOCAB["shopify"][gid],
            "category_id": category, "category": VOCAB["categories"][str(category)], "attributes": attrs}


def compare(anchor, other):
    if not other or other["kind"] != anchor["kind"]:
        return None
    a, b = anchor["attributes"], other["attributes"]
    same, different = [], []
    for key in a:
        if key in b:
            (same if a[key]["value"] == b[key]["value"] else different).append(key)
    if set(different) & {"Audience", "Cut", "Rise", "Style", "Length", "Sleeve", "Fit"}:
        return None
    strong = [key for key in same if key not in ("Color", "Audience")]
    score = 2 * len(strong) + int("Color" in same) - len(different)
    if not strong or score < 1:
        return None
    comparable = len(strong) >= 2 and not different
    return {"score": score, "strength": "Strong" if comparable else "Possible",
            "relationship": "Comparable style" if comparable else "Weak alternative",
            "shared": same, "differences": different}

def feature_tokens(profile):
    """Necessary substrings for a non-color agreement, including every synonym."""
    tokens = set()
    for key, attr in profile["attributes"].items():
        if key in ("Color", "Audience"):
            continue
        rules = STYLES[profile["kind"]] if key == "Style" else RULES[key]
        for aliases in rules:
            if aliases.split("|")[0] == attr["value"]:
                tokens.update(max(alias.split(), key=len) for alias in aliases.split("|"))
        if attr["value"] == "faux leather":
            tokens.add("leather")
    return tokens
