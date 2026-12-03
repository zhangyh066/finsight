export function EmptyState({ title, detail, limitations = [] }: {
  title: string;
  detail: string;
  limitations?: string[];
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
    </section>
  );
}
