import type { ReactNode } from "react";

export function EmptyState({ title, detail, limitations = [], children }: {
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
      {limitations.length > 0 && (
        <ul className="plain-list">
          {limitations.map((item) => <li key={item}>{item}</li>)}
        </ul>
      )}
      {children && <div className="empty-actions">{children}</div>}
    </section>
  );
}
