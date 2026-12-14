import Link from "next/link";
import { EmptyState } from "../../components/EmptyState";
import { StatusBadge } from "../../components/StatusBadge";
import { apiFetch, type EventCandidate, type EventDetail, type EventEvaluationReport } from "../../lib/api";
import { formatDate } from "../../lib/format";

export const dynamic = "force-dynamic";

const statuses = new Set(["candidate", "needs_review", "confirmed", "rejected"]);

export default async function EventsPage({ searchParams }: {
  searchParams: Promise<{ status?: string }>;
}) {
  const requested = await searchParams;
  const status = requested.status && statuses.has(requested.status) ? requested.status : "needs_review";
  const params = new URLSearchParams({ limit: "30", status });
  const [events, candidates, evaluation] = await Promise.all([
    apiFetch<EventDetail[]>("/api/finsight/events"),
    apiFetch<EventCandidate[]>(`/api/finsight/events/candidates?${params}`),
    apiFetch<EventEvaluationReport>("/api/finsight/events/evaluation"),
  ]);

  return (
    <>
      <div className="page-title">
        <h1>财经事件</h1>
        <p>浏览事件时间线和系统自动发现的相似报道，点击标题即可阅读原文。</p>
      </div>
      <section className="stats-grid">
        <div className="stat-card"><span className="stat-label">事件档案</span><strong className="stat-value">{events.length}</strong><span className="stat-note">已建立的事件时间线</span></div>
        <div className="stat-card"><span className="stat-label">相似报道关联</span><strong className="stat-value">{evaluation.candidate_total}</strong><span className="stat-note">自动语义与规则分析</span></div>
        <div className="stat-card"><span className="stat-label">当前展示</span><strong className="stat-value">{candidates.length}</strong><span className="stat-note">最多展示 30 组</span></div>
      </section>
      <section className="section mt-0">
        <h2>事件时间线 · {events.length}</h2>
        {events.length ? events.map(({ event, members, revision_count }) => (
          <Link href={`/events/${encodeURIComponent(event.event_id)}`} className="card block" key={event.event_id}>
            <div className="news-meta">
              <StatusBadge status={event.status} />
              <span>{event.event_type}</span>
              <span>{members.length} 篇报道</span>
              <span>{revision_count} 个历史版本</span>
            </div>
            <h2 className="news-title">{event.event_title}</h2>
            <p className="news-excerpt">{event.summary}</p>
            <p className="small muted mt-2">{formatDate(event.first_seen_at)} 至 {formatDate(event.last_seen_at)}</p>
          </Link>
        )) : <EmptyState title="暂无事件档案" detail="可先在下方浏览系统发现的相似报道。" />}
      </section>
      <section className="section">
        <div className="section-header">
          <div><h2>相似报道</h2><p>系统自动计算标题和正文关联，并标出内容差异。</p></div>
          <span className="small muted">{candidates.length} 组</span>
        </div>
        {candidates.length ? candidates.map((candidate) => (
          <article className="card" key={candidate.candidate_id}>
            <div className="news-meta">
              <span className="chip">语义相似度 {(candidate.semantic_score * 100).toFixed(0)}%</span>
              <span>标题相似度 {(candidate.title_similarity * 100).toFixed(0)}%</span>
              {candidate.conflict_reasons.map((reason) => <span className="chip" key={reason}>{reason}</span>)}
            </div>
            <div className="two-column">
              <a href={candidate.left_url} target="_blank" rel="noreferrer" className="text-link">{candidate.left_title} ↗<br /><small>{formatDate(candidate.left_published_at)}</small></a>
              <a href={candidate.right_url} target="_blank" rel="noreferrer" className="text-link">{candidate.right_title} ↗<br /><small>{formatDate(candidate.right_published_at)}</small></a>
            </div>
          </article>
        )) : <EmptyState title="当前没有相似报道" detail="采集更多新闻后，系统会自动更新关联结果。" />}
      </section>
    </>
  );
}
