import Link from "next/link";

export default function UpgradePrompt({ message }: { message: string }) {
  return (
    <div role="alert" className="card border-accent p-4 flex flex-wrap items-center justify-between gap-3 text-sm">
      <p>{message}</p>
      <Link href="/settings/billing" className="btn-accent">View plan</Link>
    </div>
  );
}
