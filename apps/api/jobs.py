"""Collection runs via external cron. The API starts no background jobs."""

# TODO: Schedule newsletter_ingest.poll_imap separately every 30 minutes, inside
# db.tenant_context set to INBOX_TENANT_ID.
# TODO: Schedule weekly reports: for each tenant with a watchlist, add a queued report and call reports.start(), a few at a time.
