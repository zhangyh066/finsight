import type { ReactNode } from "react";

export function EmptyState({ title, detail, children }: {
  title: string;
  detail: string;
  limitations?: string[];
  children?: ReactNode;
}) {
  return (
    <section className="empty-state">
      <span className="empty-mark">∅</span>
      <h2>{title}</h2>
      <p>{detail}</p>
      {children && <div className="empty-actions">{children}</div>}
    </section>
  );
}
