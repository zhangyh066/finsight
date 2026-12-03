import Link from "next/link";
import { EmptyState } from "../../components/EmptyState";
import { EventReviewWorkspace } from "../../components/EventReviewWorkspace";
import { StatusBadge } from "../../components/StatusBadge";
import { apiFetch, type EventCandidate, type EventDetail, type EventEvaluationReport } from "../../lib/api";
import { formatDate } from "../../lib/format";

export const dynamic = "force-dynamic";

const statuses = new Set(["candidate", "needs_review", "confirmed", "rejected"]);

function percent(value: number | null): string {
  return value === null ? "未计算" : `${(value * 100).toFixed(1)}%`;
}

export default async function EventsPage({ searchParams }: {
  searchParams: Promise<{ status?: string }>;
}) {
  const requested = await searchParams;
  const status = requested.status && statuses.has(requested.status) ? requested.status : "needs_review";
  const params = new URLSearchParams({ limit: "12", status });
  const [events, candidates, evaluation] = await Promise.all([
    apiFetch<EventDetail[]>("/api/finsight/events"),
    apiFetch<EventCandidate[]>(`/api/finsight/events/candidates?${params}`),
    apiFetch<EventEvaluationReport>("/api/finsight/events/evaluation"),
  ]);

  return (
    <>
      <div className="page-title">
        <span className="eyebrow">EVENT CENTER</span>
        <h1>财经事件中心</h1>
        <p>事件档案与候选关联分开呈现。语义相似只形成候选，确认或拒绝都需要原文复核。</p>
      </div>
      <section className="stats-grid">
        <div className="stat-card"><span className="stat-label">候选总数</span><strong className="stat-value">{evaluation.candidate_total}</strong><span className="stat-note">只表示已保存候选</span></div>
        <div className="stat-card"><span className="stat-label">已人工评审</span><strong className="stat-value">{evaluation.reviewed_candidate_count}</strong><span className="stat-note">覆盖率 {percent(evaluation.review_coverage)}</span></div>
        <div className="stat-card"><span className="stat-label">待人工评审</span><strong className="stat-value">{evaluation.pending_candidate_count}</strong><span className="stat-note">不能当作负样本</span></div>
        <div className="stat-card"><span className="stat-label">已评审候选接受率</span><strong className="stat-value">{percent(evaluation.observed_acceptance_rate)}</strong><span className="stat-note">不是事件聚类准确率</span></div>
      </section>
      <div className="alert alert-info">
        <StatusBadge status={evaluation.status} /> 候选 Precision：{percent(evaluation.candidate_precision)} · 事件聚类 Precision / Recall：{percent(evaluation.event_cluster_precision)} / {percent(evaluation.event_cluster_recall)}。有效评审少于 {evaluation.minimum_reviewed_candidates} 条时不计算候选 Precision。
      </div>
      <section className="section mt-0">
        <div className="section-header">
          <h2>已复核事件 · {events.length}</h2>
          <span className="small muted">关联不等于独立事实验证</span>
        </div>
        {events.length ? events.map(({ event, members, revision_count }) => (
          <Link href={`/events/${encodeURIComponent(event.event_id)}`} className="card block" key={event.event_id}>
            <div className="news-meta">
              <StatusBadge status={event.status} />
              <span>{event.event_type}</span>
              <span>{members.length} 篇材料</span>
              <span>{revision_count} 个历史版本</span>
            </div>
            <h2 className="news-title">{event.event_title}</h2>
            <p className="news-excerpt">{event.summary}</p>
            <p className="small muted mt-2">{formatDate(event.first_seen_at)} 至 {formatDate(event.last_seen_at)} · 复核人 {event.reviewer}</p>
          </Link>
        )) : <EmptyState title="暂无已复核事件" detail="候选不会自动转为事件，需要先完成原文复核。" />}
      </section>
      <section className="section">
        <div className="section-header">
          <div><h2>候选人工复核</h2><p>高分不代表同一事件；数字、文档和主体差异需要逐项核对。</p></div>
          <span className="small muted">当前筛选显示 {candidates.length} 条</span>
        </div>
        <form className="form-inline" method="get">
          <select className="select" name="status" defaultValue={status} aria-label="候选状态筛选">
            <option value="needs_review">待核查</option>
            <option value="candidate">候选</option>
            <option value="confirmed">已确认</option>
            <option value="rejected">已拒绝</option>
          </select>
          <button className="button" type="submit">筛选候选</button>
        </form>
        {candidates.length ? <EventReviewWorkspace initialCandidates={candidates} /> : (
          <EmptyState title="当前状态没有候选" detail="可以切换状态查看其他记录；系统不会为了填满列表自动创建事件。" />
        )}
      </section>
    </>
  );
}
