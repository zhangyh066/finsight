import Link from "next/link";
import { StatusBadge } from "../../../components/StatusBadge";
import { apiFetch, type EventDetail } from "../../../lib/api";
import { formatDate } from "../../../lib/format";

export const dynamic = "force-dynamic";

export default async function EventDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const detail = await apiFetch<EventDetail>(`/api/finsight/events/${id}`);
  const { event, members, revision_count } = detail;

  return (
    <>
      <div className="page-title">
        <Link href="/events" className="section-link">← 返回事件中心</Link>
        <div className="news-meta mt-2"><StatusBadge status={event.status} /><span>{event.event_type}</span></div>
        <h1 className="mt-1">{event.event_title}</h1>
        <p>{event.summary}</p>
      </div>
      <section className="stats-grid">
        <div className="stat-card"><span className="stat-label">原始材料</span><strong className="stat-value">{members.length}</strong><span className="stat-note">篇</span></div>
        <div className="stat-card"><span className="stat-label">首次发现</span><strong className="stat-value small-value">{formatDate(event.first_seen_at)}</strong><span className="stat-note">原始发布时间</span></div>
        <div className="stat-card"><span className="stat-label">最近报道</span><strong className="stat-value small-value">{formatDate(event.last_seen_at)}</strong><span className="stat-note">原始发布时间</span></div>
        <div className="stat-card"><span className="stat-label">历史版本</span><strong className="stat-value">{revision_count}</strong><span className="stat-note">追加与修改保留</span></div>
      </section>
      <div className="two-column">
        <section className="card">
          <h2>事件时间线</h2>
          <div className="timeline mt-3">
            {members.map((member) => (
              <article className="timeline-item" key={member.news_id}>
                <time className="timeline-date">{formatDate(member.published_at)}</time>
                <h3 className="timeline-title">{member.title}</h3>
                <p className="small muted">{member.source_id} · {member.feed_id}</p>
                <div className="news-actions">
                  <Link href={`/news/${encodeURIComponent(member.news_id)}`} className="text-link">查看平台材料</Link>
                  <a href={member.original_url} target="_blank" rel="noreferrer" className="text-link muted-link">原始来源 ↗</a>
                </div>
              </article>
            ))}
          </div>
        </section>
        <aside className="card">
          <h2>复核信息</h2>
          <dl className="detail-grid">
            <div className="detail-item"><dt>event_id</dt><dd className="code">{event.event_id}</dd></div>
            <div className="detail-item"><dt>复核人</dt><dd>{event.reviewer}</dd></div>
            <div className="detail-item"><dt>平台创建</dt><dd>{formatDate(event.created_at)}</dd></div>
            <div className="detail-item"><dt>平台更新</dt><dd>{formatDate(event.updated_at)}</dd></div>
          </dl>
          <h3 className="mt-3">复核依据</h3>
          <p className="content-box">{event.verification_notes}</p>
          <ul className="plain-list">
            {detail.limitations.map((item) => <li key={item}>{item}</li>)}
          </ul>
        </aside>
      </div>
    </>
  );
}
