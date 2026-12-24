"""Offer policy shared by current listings, history and report queries."""
import json
from datetime import datetime, timezone

from freshness import MAX_AGE
import os
from functools import lru_cache

from sqlalchemy import and_, case, bindparam

from models import Source


@lru_cache(maxsize=1)
def _markets(raw):
    try:
        mapping = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(mapping, dict):
        return {}
    return {url: code for url, code in mapping.items()
            if isinstance(code, str) and len(code) == 2 and code.isascii() and code.isupper()
            and code.isalpha() and code not in ("XX", "ZZ")}


def market(url):
    # Storefront currency alone cannot establish a common country of sale.
    return _markets(os.getenv("PENDULUM_SOURCE_MARKETS", "{}")).get(url)


# Storefront currencies recognized by Intl.NumberFormat's supportedValuesOf.
# Reject placeholders and arbitrary three-letter strings. Reuse one SQL bind
# across the range, markdown and change expressions.
CURRENCIES = """
AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN
BZD CAD CDF CHF CLP CNY COP CRC CUC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL
GHS GIP GMD GNF GTQ GYD HKD HNL HRK HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF
KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR
MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG
SEK SGD SHP SLE SLL SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD
UYU UZS VES VND VUV WST XAF XCD XCG XDR XOF XPF XSU YER ZAR ZMW ZWG ZWL
""".split()
_CODES = bindparam("offer_currencies", CURRENCIES, expanding=True)


def fresh_since():
    return datetime.now(timezone.utc) - MAX_AGE


def eligible(snapshot):
    return and_(snapshot.available, snapshot.price > 0, Source.currency.in_(_CODES))


def advertised(snapshot):
    return and_(eligible(snapshot), snapshot.compare_at_price > snapshot.price)


def offer_price(snapshot):
    return case((eligible(snapshot), snapshot.price))


def discount(snapshot):
    return case((advertised(snapshot), 100.0 - 100.0 * snapshot.price / snapshot.compare_at_price),
                (and_(eligible(snapshot), snapshot.compare_at_price > 0), 0))


def percentage(value):
    if value is None:
        return None
    return min(99.9, max(0.1, round(float(value), 1))) if value > 0 else 0


def evidence(row):
    return {"variant_id": row.id, "size": row.size, "color": row.color,
            "price": float(row.price), "compare_at_price": float(row.compare_at_price)
            if row.compare_at_price and row.compare_at_price > 0 else None}
