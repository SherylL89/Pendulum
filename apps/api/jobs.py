"""Scheduled jobs. Enable with ENABLE_SCHEDULER=1 (safe to run in a single web process
for this scale; move to a dedicated worker when traffic grows)."""

import os

import newsletter_ingest
import scraper
from db import tenant_context


def start():
    if os.environ.get("ENABLE_SCHEDULER") != "1":
        return None
    from apscheduler.schedulers.background import BackgroundScheduler

    sched = BackgroundScheduler(timezone="UTC")
    sched.add_job(scraper.snapshot, "cron", hour=6, id="daily-snapshot")
    if os.getenv("INBOX_TENANT_ID"):
        sched.add_job(_scoped, "interval", minutes=30, id="imap-poll",
                      args=[newsletter_ingest.poll_imap, int(os.environ["INBOX_TENANT_ID"])])
    if os.getenv("TREND_TENANT_ID"):
        sched.add_job(_scoped, "cron", day_of_week="mon", hour=7, id="weekly-trend",
                      args=[_weekly_trend, int(os.environ["TREND_TENANT_ID"])])
    sched.start()
    return sched


def _weekly_trend():
    # local import to avoid circulars
    from trend_agent import run_trend_agent

    run_trend_agent()


def _scoped(job, tenant_id):
    scope = tenant_context.set(tenant_id)
    try:
        return job()
    finally:
        tenant_context.reset(scope)
