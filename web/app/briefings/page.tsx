import { EmptyState } from "../../components/EmptyState";
import { StatusBadge } from "../../components/StatusBadge";
import { apiFetch, type Briefing } from "../../lib/api";
import { formatDate } from "../../lib/format";

export const dynamic = "force-dynamic";

function currentDate(): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return `${values.year}-${values.month}-${values.day}`;
}

export default async function BriefingsPage({ searchParams }: {
  searchParams: Promise<{ date?: string }>;
}) {
  const { date = currentDate() } = await searchParams;
  const briefing = await apiFetch<Briefing>("/api/finsight/briefings/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ date, top_k: 3 }),
  });
  const { coverage } = briefing;

  return (
    <>
      <div className="page-title">
        <span className="eyebrow">DAILY EVIDENCE BRIEFING</span>
        <h1>今日财经简报</h1>
        <p>{briefing.briefing_date} · 由确定性模板生成，每项均保留真实证据，不使用外部 LLM。</p>
      </div>
      <form className="form-inline" method="get">
        <input className="input" type="date" name="date" defaultValue={briefing.briefing_date} aria-label="简报日期" />
        <button className="button" type="submit">生成指定日期简报</button>
        <StatusBadge status={briefing.status} />
      </form>
      <section className="stats-grid">
        <div className="stat-card"><span className="stat-label">当日材料</span><strong className="stat-value">{coverage.news_count}</strong><span className="stat-note">按原始发布时间</span></div>
        <div className="stat-card"><span className="stat-label">已复核事件</span><strong className="stat-value">{coverage.confirmed_event_count}</strong><span className="stat-note">不以候选替代</span></div>
        <div className="stat-card"><span className="stat-label">待核查候选</span><strong className="stat-value">{coverage.needs_review_candidate_count}</strong><span className="stat-note">保留冲突原因</span></div>
        <div className="stat-card"><span className="stat-label">feed 摘要</span><strong className="stat-value">{coverage.excerpt_count}</strong><span className="stat-note">不代表完整正文</span></div>
      </section>
      <div className="alert alert-info">
        <span>简报 ID <span className="code">{briefing.briefing_id}</span></span> · 生成于 {formatDate(briefing.generated_at)}
      </div>

      <div className="two-column">
        <div>
          {briefing.sections.map((section) => (
            <section className="card mt-2" key={section.section_id}>
              <div className="section-header">
                <h2>{section.title}</h2>
                <StatusBadge status={section.status} />
              </div>
              <div className="news-list">
                {section.items.map((item, index) => (
                  <article className="claim" key={`${section.section_id}-${index}`}>
                    <p className="claim-text">{item.text}</p>
                    {item.evidence_ids.length > 0 && <span className="claim-ids">{item.evidence_ids.join(" · ")}</span>}
                  </article>
                ))}
              </div>
            </section>
          ))}
        </div>
        <aside className="card">
          <h2>证据与原始来源</h2>
          <p className="small muted">共 {briefing.evidence.length} 条去重证据，点击可核对原文。</p>
          <div className="news-list mt-2">
            {briefing.evidence.map((item) => (
              <article className="topic-card" key={item.evidence_id}>
                <div className="news-meta">
                  <span className="chip">{item.kind}</span>
                  <span>{item.source}</span>
                </div>
                <h3 className="news-title">{item.title}</h3>
                {item.url && <a href={item.url} target="_blank" rel="noreferrer" className="text-link">核对原文 ↗</a>}
              </article>
            ))}
          </div>
          {!briefing.evidence.length && <EmptyState title="本日没有证据" detail="没有可支持简报的真实材料，不生成虚构新闻。" />}
          <h3 className="mt-3">解释边界</h3>
          <ul className="plain-list">{briefing.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
        </aside>
      </div>
    </>
  );
}
