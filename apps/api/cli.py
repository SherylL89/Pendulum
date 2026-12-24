"""One-shot commands for managed cron. Emit one JSON report on stdout."""

import argparse
import json
import sys
import time
from contextlib import redirect_stdout


def collect() -> dict:
    # Keep scraper diagnostics (including SCRAPE_SOURCES parsing) off stdout.
    with redirect_stdout(sys.stderr):
        import scraper

        result = scraper.snapshot()
        # The snapshots are already committed. Whatever is not enriched stays pending for
        # the next run, so an enrichment error must not fail the collection.
        try:
            import enrich

            enrichment = enrich.run()
        except Exception as exc:
            print(f"ERROR: enrichment failed: {type(exc).__name__}: {exc}")
            enrichment = {"error": type(exc).__name__}
        if result["items"]:
            import report_cache
            report_cache.warm()
    return {
        "status": "success" if result["mode"] == "live" and not result["failures"]
        and result["derived_refreshed"] else "failed",
        "derived_refreshed": result["derived_refreshed"],
        "items": result["items"],
        "sources": [{"source": row["url"], "status": row["status"], "items": row["items"]}
                    for row in result["sources"]],
        "enrichment": enrichment,
    }


def freshness() -> dict:
    from db import SessionLocal
    from freshness import source_freshness

    with SessionLocal() as db:
        rows = source_freshness(db)
    healthy = bool(rows) and not any(row["overdue"] for row in rows)
    return {"status": "success" if healthy else "failed", "sources": rows}


def deliver_digest(cadence):
    from digest_email import deliver
    return deliver(cadence)


def discovery_job(probe=False):
    with redirect_stdout(sys.stderr):
        import discovery

        return discovery.probe_pending() if probe else discovery.discover()


def sync_sales():
    from sales_sync import sync_all
    return sync_all()


def main(argv=None) -> int:
    commands = {"collect": collect, "freshness": freshness, "sync-sales": sync_sales,
                "discover": discovery_job, "probe-candidates": lambda: discovery_job(True),
                "digest-daily": lambda: deliver_digest("daily"),
                "digest-weekly": lambda: deliver_digest("weekly")}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=commands)
    command = parser.parse_args(argv).command
    start = time.monotonic()
    try:
        report = commands[command]()
    except Exception as exc:
        report = {"status": "failed", "error": type(exc).__name__}
    report.update(command=command, duration_seconds=round(time.monotonic() - start, 3))
    print(json.dumps(report, default=lambda timestamp: timestamp.isoformat()))
    return int(report["status"] != "success")


if __name__ == "__main__":
    sys.exit(main())
