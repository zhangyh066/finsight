import Link from "next/link";
import { StatusBadge } from "../../components/StatusBadge";
import { apiFetch, type TopicSummary } from "../../lib/api";

export const dynamic = "force-dynamic";

export default async function TopicsPage() {
  const topics = await apiFetch<TopicSummary[]>("/api/finsight/topics");
  return (
    <>
      <div className="page-title">
        <h1>热点主题中心</h1>
        <p>主题来自版本化别名与原文命中。数量只描述当前采集样本，不表示市场热度。</p>
      </div>
      <div className="alert alert-info">按主题浏览相关新闻，并追踪同一主题的新闻数量变化。</div>
      <div className="topic-grid">
        {topics.map((topic) => (
          <Link href={`/topics/${topic.topic_id}`} className="topic-card" key={topic.topic_id}>
            <div className="news-card-topline">
              <h3>{topic.canonical_name}</h3>
              <StatusBadge status={topic.event_count ? "confirmed" : "candidate"} />
            </div>
            <span className="topic-count">{topic.news_count}</span>
            <p>条相关新闻</p>
            <p>{topic.event_count} 个事件档案</p>
            <div className="chip-list">
              {topic.aliases.slice(0, 5).map((alias) => <span className="chip" key={alias}>{alias}</span>)}
            </div>
          </Link>
        ))}
      </div>
    </>
  );
}
