# Dedicated newsletter inbox

One API deployment can read one team's dedicated IMAP mailbox. The API never sends mail, subscribes an address, or schedules polls. Local keyword rules classify imported and manually submitted messages even when model credentials are present. The campaign calendar analyzes saved text on demand.

## Operator setup

1. Use a mailbox reserved for this tenant. Everyone on the team can read imported messages, including previously unseen mail already in INBOX. Never bind a personal or shared mailbox. Before changing tenants, replace the mailbox and credentials as well. Read-only polling leaves prior deliveries in the original mailbox.
2. From `apps/api`, run `alembic upgrade head` as the schema owner before rolling out the API. Revision `0014_newsletter_receipts` adds a tenant-scoped deduplication table and a unique owner index on existing newsletters. On PostgreSQL the non-owner API role needs `SELECT` and `INSERT` on `newsletter_receipts` alongside existing newsletter access. Keep row-level security enabled. Downgrading removes receipts, so earlier mail could be imported again.
3. Find the intended team's numeric ID under **Newsletters → Inbox → Dedicated inbox** while signed in as its admin. Cross-check the ID with the account owner. Configure the following on the API server using its environment and secret manager. Never expose mailbox settings in browser variables, logs or source control.

| Setting | Value |
| --- | --- |
| `INBOX_TENANT_ID` | Exact numeric team ID |
| `IMAP_HOST` | Provider's IMAP hostname only, without a scheme or port |
| `IMAP_USER` | Dedicated mailbox login, usually its full address |
| `IMAP_PASSWORD` | Provider-approved mailbox or app password |

4. Restart the API with all four settings. The repository's Compose service only forwards the tenant ID by default. When using Compose, also pass the three IMAP variables into the API service via deployment configuration. A local environment file alone does not forward them. Allow outbound TLS to the provider on port 993. Certificate and hostname verification are required. Providers that only support OAuth or STARTTLS need a separate integration.
5. Open **Dedicated inbox** as the team's admin. **Configured** means all settings are present for this team. **Test connection** checks TLS, login and read-only INBOX selection without searching or fetching mail. **Poll inbox** imports unseen mail. Check saved subjects, dates, classification and campaign terms against authorized source messages. A successful test alone establishes neither capture rate nor classification accuracy.

## Polling and recovery

- The API searches for unseen UIDs, excludes already saved identities and attempts up to 50 deliveries per poll. Remote messages stay unread. Reading them in another client before import can hide them from search. Use a fresh dedicated inbox or review existing unseen mail before the first poll. Historical Pendulum rows have no IMAP receipts.
- Each newsletter and its receipts commit together. The mailbox account, UIDVALIDITY and UID identify a delivery. Sender address plus Message-ID identifies redeliveries across UID changes. Without Message-ID, identical raw bytes count as a duplicate. Reused sender IDs can therefore hide later messages, and changed bytes without an ID can create duplicates. Receipt hashes remain private to the tenant.
- The poll requests at most 2 MiB plus a one-byte overflow check per message. Missing arrival dates, unusable content, oversized messages and failed fetches get no receipt. Review persistent failures in the provider mailbox. Move unimportable mail out of INBOX after review if it blocks later batches. Pendulum never moves or marks it. Only plain text or extracted HTML text is saved, without attachments or remote asset downloads.
- Network operations use an eight-second socket timeout. The poll stops starting new fetches after 25 seconds. Connection setup, in-flight operations and cleanup can extend total elapsed time. Retry after a timeout or interruption. Previously committed messages remain saved.
- The report separates imported rows, duplicate deliveries, failed messages, oversized messages and unattempted pending deliveries. Previously recorded UIDs are skipped before counting. Poll again for pending deliveries. Check team binding, server settings, provider permissions and migration state on errors. Do not paste credentials, message contents or provider diagnostics into tickets.

## Authenticated API

Team admins can call `GET /newsletters/inbox/status`, `POST /newsletters/inbox/test` and `POST /newsletters/poll` with the usual bearer session. Other tenants see only their own configuration state and cannot test or poll this inbox.

`POST /newsletters/ingest` remains available to signed-in writers independently of IMAP. Submit `subject`, optional `body`, optional `brand` and an optional stable `message_id`. The session selects the tenant. Retry with the same ID to receive the original newsletter ID. Omitting it preserves the existing behavior of creating a new row each time. Manual and IMAP identities are separate. Do not expose this endpoint as an unauthenticated webhook.
