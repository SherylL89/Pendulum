"""Collection runs via external cron. The API starts no background jobs."""

# TODO: Schedule newsletter_ingest.poll_imap separately every 30 minutes, inside
# db.tenant_context set to INBOX_TENANT_ID.
# TODO: Schedule trend_agent.run_trend_agent separately on Mondays at 07:00 UTC,
# inside db.tenant_context set to TREND_TENANT_ID.
