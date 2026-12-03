import { statusLabel } from "../lib/format";

export function StatusBadge({ status }: { status: string }) {
  const tone = ["available", "confirmed", "completed", "collected", "auto", "reviewed", "adjudicated"].includes(status)
    ? "success"
    : ["partial", "needs_review", "candidate", "hint", "needs_input", "unlabeled", "stale", "insufficient"].includes(status)
      ? "warning"
      : "danger";
  return <span className={`badge badge-${tone}`}>{statusLabel(status)}</span>;
}
