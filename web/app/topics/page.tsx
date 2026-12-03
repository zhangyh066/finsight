import Link from "next/link";
import { StatusBadge } from "../../components/StatusBadge";
import { apiFetch, type TopicSummary } from "../../lib/api";

export const dynamic = "force-dynamic";

export default async function TopicsPage() {
  const topics = await apiFetch<TopicSummary[]>("/api/finsight/topics");
  return (
    <>
      <div className="page-title">
        <span className="eyebrow">TOPIC CENTER</span>
        <h1>热点主题中心</h1>
        <p>主题来自版本化别名与原文命中。数量只描述当前采集样本，不表示市场热度。</p>
      </div>
      <div className="alert alert-info">主题关联不等于事件关联。同一篇新闻可属于多个主题，通用别名也可能需要人工复核。</div>
      <div className="topic-grid">
        {topics.map((topic) => (
          <Link href={`/topics/${topic.topic_id}`} className="topic-card" key={topic.topic_id}>
            <div className="news-card-topline">
              <h3>{topic.canonical_name}</h3>
              <StatusBadge status={topic.event_count ? "confirmed" : "candidate"} />
            </div>
            <span className="topic-count">{topic.news_count}</span>
            <p>条相关新闻</p>
            <p>{topic.event_count} 个已复核事件 · {topic.match_version}</p>
            <div className="chip-list">
              {topic.aliases.slice(0, 5).map((alias) => <span className="chip" key={alias}>{alias}</span>)}
            </div>
          </Link>
        ))}
      </div>
    </>
  );
}
