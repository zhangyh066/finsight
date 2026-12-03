import Link from "next/link";
import { EmptyState } from "../../../components/EmptyState";
import { StatusBadge } from "../../../components/StatusBadge";
import { apiFetch, type TopicDetail } from "../../../lib/api";
import { formatDate } from "../../../lib/format";

export const dynamic = "force-dynamic";

export default async function TopicDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const detail = await apiFetch<TopicDetail>(`/api/finsight/topics/${id}`);
  const { topic, news, related_events, trend } = detail;

  return (
    <>
      <div className="page-title">
        <Link href="/topics" className="section-link">← 返回主题中心</Link>
        <div className="news-meta mt-2"><StatusBadge status={topic.event_count ? "confirmed" : "candidate"} /><span>{topic.topic_type}</span></div>
        <h1 className="mt-1">{topic.canonical_name}</h1>
        <p>{topic.news_count} 条相关新闻 · {topic.event_count} 个已复核事件 · {topic.match_version}</p>
      </div>
      <div className="chip-list">
        {topic.aliases.map((alias) => <span className="chip" key={alias}>{alias}</span>)}
      </div>
      <div className="two-column">
        <div>
          <section className="card">
            <h2>原文命中证据</h2>
            <p className="small muted">展示命中别名、字段与上下文，不用主题代替完整语义。</p>
            <div className="news-list mt-2">
              {news.map((item) => (
                <article className="news-card" key={item.news_id}>
                  <div className="news-meta">
                    <span className="chip">{item.matched_alias}</span>
                    <span>{item.match_field}</span>
                    <span>偏移 {item.start_offset}–{item.end_offset}</span>
                    <span>{formatDate(item.published_at)}</span>
                  </div>
                  <h3 className="news-title">{item.title}</h3>
                  <p className="news-excerpt">{item.evidence_text}</p>
                  <div className="news-actions">
                    <Link href={`/news/${encodeURIComponent(item.news_id)}`} className="text-link">查看材料</Link>
                    <a href={item.original_url} target="_blank" rel="noreferrer" className="text-link muted-link">原始来源 ↗</a>
                  </div>
                </article>
              ))}
            </div>
            {!news.length && <EmptyState title="当前没有直接命中" detail="该主题在当前采集样本中缺少原文别名命中。" />}
          </section>
          <section className="card mt-3">
            <h2>按日发布数量</h2>
            <p className="small muted">按原始发布时间统计，不能解释为市场热度。</p>
            <table className="full-width small">
              <thead><tr><th align="left">日期</th><th align="right">新闻数</th></tr></thead>
              <tbody>
                {trend.map((point) => <tr key={point.date}><td className="detail-item">{point.date}</td><td className="detail-item" align="right">{point.news_count}</td></tr>)}
              </tbody>
            </table>
          </section>
        </div>
        <aside className="card">
          <h2>相关已复核事件</h2>
          {related_events.length ? related_events.map((event) => (
            <Link href={`/events/${encodeURIComponent(event.event_id)}`} className="topic-card block mt-2" key={event.event_id}>
              <StatusBadge status={event.status} />
              <h3>{event.event_title}</h3>
              <p>{event.event_type}</p>
              <p>{formatDate(event.last_seen_at)}</p>
            </Link>
          )) : <p className="alert alert-info">当前没有已复核事件关联。主题相同不会自动形成事件。</p>}
          <h3 className="mt-3">解释边界</h3>
          <ul className="plain-list">
            {detail.limitations.map((item) => <li key={item}>{item}</li>)}
          </ul>
        </aside>
      </div>
    </>
  );
}
