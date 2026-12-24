"""Digest HTML and SMTP delivery. Keep Python's stdlib email package importable."""
import os
import smtplib
import ssl
from email.message import EmailMessage
from html import escape
from urllib.parse import urlsplit

import jwt
from sqlalchemy import select, text

import auth
import billing
import digest
from db import SessionLocal
from models import Tenant, User


def _daily(data):
    yield f"<p>{data['complete_sources']} of {data['source_count']} sources collected today. " \
          f"{data['comparable_sources']} have consecutive complete days.</p>"
    for key, title in (("new_products", "Products first spotted"), ("price_drops", "Price drops"),
                       ("markdowns", "New or deeper markdowns"), ("restocks", "Observed restocks")):
        group = data[key]
        count = group["count"]
        yield f"<h3>{title} · {count if count is not None else 'Awaiting data'}</h3>"
        for item in group["items"]:
            previous = item["compare_at_price" if key == "markdowns" else "previous_price"]
            price = item["price"]
            if previous is not None and key in ("price_drops", "markdowns"):
                price = f"{previous} → {price}"
            detail = " · ".join(filter(None, (item["source"], item["color"], item["size"])))
            yield (f"<p><strong>{escape(item['title'])}</strong> · {escape(item['currency'])} {price}"
                   f"<br><small>{escape(detail)}</small></p>")
    yield "<small>Up to 10 examples per section. Price and stock events count variants.</small>"


def _weekly(data):
    if not data["categories"] and not data["events"]:
        yield "<p>No complete observations available this week.</p>"
    for row in data["categories"][:10]:
        delta = row["product_change"]
        change = f" ({delta:+})" if delta is not None else ""
        shift = row["price_change"]
        movement = f" ({float(shift):+.2f})" if shift is not None else ""
        yield (f"<p><strong>{escape(row['category'] or 'Uncategorized')}</strong> · "
               f"{row['products']} products{change} · average {escape(row['currency'])} "
               f"{row['average_price']}{movement}<br><small>{escape(row['source'])} · "
               f"{row['first_day']} – {row['last_day']}</small></p>")
    for event in data["events"][:10]:
        yield (f"<p>{escape(event['source'])} · {event['events']} observed "
               f"{escape(event['event_type'])} events</p>")


def render_html(report: dict, unsubscribe: str) -> str:
    weekly = report["cadence"] == "weekly"
    period = (report["start"] + " – " if weekly else "") + report["date"]
    parts = ['<main style="max-width:600px;margin:auto;padding:28px;color:#242622;'
             'font:15px/1.6 Arial,sans-serif"><strong>PENDULUM</strong>',
             f'<p>{period} UTC</p>']
    if weekly:
        parts.append("<h2>Across the market</h2>")
        parts.extend(_weekly(report["market"]))
    parts.append("<h2>Your watchlist</h2>")
    if not report["watchlist"]["source_count"]:
        parts.append("<p>No active sources on your watchlist.</p>")
    else:
        parts.extend((_weekly if weekly else _daily)(report["watchlist"]))
    parts.append(f'<hr><a style="color:#555" href="{escape(unsubscribe)}">Unsubscribe from digests</a></main>')
    return "".join(parts)


def send_html(recipient: str, subject: str, html: str):
    message = EmailMessage()
    message["From"] = os.environ["FROM_EMAIL"]
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(html, subtype="html")
    host, port = os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587"))
    context = ssl.create_default_context()
    connection = (smtplib.SMTP_SSL(host, port, timeout=20, context=context) if port == 465
                  else smtplib.SMTP(host, port, timeout=20))
    with connection as smtp:
        if port != 465:
            smtp.starttls(context=context)
        if os.getenv("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(message, to_addrs=[recipient])


def send(report: dict, tenant_id: int, user_id: int, recipient: str):
    base = os.environ["PUBLIC_API_URL"].rstrip("/")
    if urlsplit(base).scheme != "https" or not urlsplit(base).hostname:
        raise ValueError("PUBLIC_API_URL must be an HTTPS URL")
    token = jwt.encode({"aud": "unsubscribe", "uid": user_id, "tid": tenant_id},
                       auth.signing_key(), algorithm="HS256")
    link = f"{base}/digest/unsubscribe?token={token}"
    send_html(recipient, f"Pendulum · {report['cadence'].title()} digest · {report['date']}",
              render_html(report, link))


def deliver(cadence: digest.Cadence) -> dict:
    day = digest.today()
    with SessionLocal() as db:
        query = ("SELECT * FROM digest_tenant_ids() ORDER BY 1"
                 if db.get_bind().dialect.name == "postgresql" else "SELECT id FROM tenants ORDER BY id")
        tenants = list(db.scalars(text(query)))
        market = digest.market_layer(db, day) if cadence == "weekly" else None
    sent = failed = tenant_errors = 0
    for tid in tenants:
        try:
            with SessionLocal(tenant_id=tid) as db:
                if cadence not in billing.PLANS[db.get(Tenant, tid).plan]["digests"]:
                    continue
                users = db.execute(select(User.id, User.email).where(
                    User.password_hash.is_not(None), ~User.digest_unsubscribed).order_by(User.id)).all()
                if not users:
                    continue
                report = (digest.daily_digest(db, tid, day) if cadence == "daily" else
                          digest.weekly_digest(db, tid, day, market=market))
        except Exception:
            tenant_errors += 1
            continue
        for uid, email in users:
            try:
                send(report, tid, uid, email)
                sent += 1
            except Exception:
                failed += 1
    return {"status": "failed" if failed or tenant_errors else "success",
            "sent": sent, "failed": failed, "tenant_errors": tenant_errors}
