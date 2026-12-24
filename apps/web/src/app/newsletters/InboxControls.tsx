import { useState } from "react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type Status = { configured: boolean; tenant_id: number };
type Report = { ingested: number; failed: number; duplicates: number; oversized: number; remaining: number };

export default function InboxControls({ refresh }: { refresh: () => void }) {
  const { data, failed, reload } = useApi<Status>("/newsletters/inbox/status");
  const [busy, setBusy] = useState<"test" | "poll">();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  async function run(action: "test" | "poll") {
    setBusy(action);
    setError("");
    setNotice("");
    try {
      if (action === "test") {
        await api("/newsletters/inbox/test", { method: "POST" });
        setNotice("Connected to INBOX in read-only mode. No messages fetched.");
      } else {
        const result = await api<Report>("/newsletters/poll", { method: "POST" });
        setNotice(`${result.ingested} imported · ${result.duplicates} duplicate deliveries · ${result.failed} failed · ${result.oversized} over 2 MiB · ${result.remaining} pending.`
          + (result.remaining ? " Poll again for pending mail." : "")
          + (result.failed || result.oversized ? " Review skipped messages in the mailbox. You can retry safely." : ""));
      }
    } catch (e) {
      setError((e instanceof Error ? e.message : "Could not reach the API.")
        + (action === "poll" ? " Saved messages are kept. You can retry." : ""));
    } finally {
      if (action === "poll") refresh();
      setBusy(undefined);
    }
  }

  return (
    <details className="card p-4 text-sm">
      <summary className="cursor-pointer font-medium">
        Dedicated inbox · {failed ? "Status unavailable" : !data ? "Checking settings…" :
          data.configured ? "Configured" : "Not configured"}
      </summary>
      {failed && <button className="btn mt-3" onClick={reload}>Retry status</button>}
      {data && <div className="mt-3 space-y-3">
        <p className="text-ink/70">Team ID {data.tenant_id} · Admin controls</p>
        {data.configured ? <>
          <p>Test sign-in or import up to 50 unseen messages from the dedicated mailbox. Mail stays unread there. Classification uses local rules.</p>
          <div className="flex flex-wrap gap-3">
            <button className="btn disabled:opacity-50" disabled={!!busy} onClick={() => run("test")}>
              {busy === "test" ? "Testing…" : "Test connection"}
            </button>
            <button className="btn-accent disabled:opacity-50" disabled={!!busy} onClick={() => run("poll")}>
              {busy === "poll" ? "Checking mail…" : "Poll inbox"}
            </button>
          </div>
          <p role="status">{notice}</p>
          {error && <p role="alert">{error}</p>}
        </> : <p>Ask the API operator to bind a dedicated IMAP mailbox to this team using INBOX_TENANT_ID and configure IMAP_HOST, IMAP_USER and IMAP_PASSWORD on the server. Keep credentials out of messages.</p>}
      </div>}
    </details>
  );
}
