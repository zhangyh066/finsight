import Link from "next/link";
import { NewsCard } from "../components/NewsCard";
import { StatusBadge } from "../components/StatusBadge";
import {
  apiFetch,
  type AnalysisStats,
  type EventDetail,
  type FinSightStats,
  type NewsListResponse,
  type RetrievalStatus,
  type TopicSummary,
} from "../lib/api";
import { formatDate, formatNumber } from "../lib/format";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const [stats, analysis, retrieval, latest, topics, events] = await Promise.all([
    apiFetch<FinSightStats>("/api/finsight/stats"),
    apiFetch<AnalysisStats>("/api/finsight/analysis/stats"),
    apiFetch<RetrievalStatus>("/api/finsight/retrieval/status"),
    apiFetch<NewsListResponse>("/api/finsight/news?limit=4"),
    apiFetch<TopicSummary[]>("/api/finsight/topics"),
    apiFetch<EventDetail[]>("/api/finsight/events"),
  ]);

  return (
    <>
      <section className="hero">
        <span className="eyebrow">FINANCIAL INTELLIGENCE, WITH EVIDENCE</span>
        <h1>今天，先看懂正在发生什么。</h1>
        <p>
          将分散的财经信息整理为可检索的新闻、事件与主题。每个结论都保留来源，
          每个数据缺口都如实呈现，不用 AI 代替事实判断。
        </p>
        <div className="hero-actions">
          <Link href="/agent" className="button button-accent">开始研究</Link>
          <Link href="/news" className="button button-secondary">浏览真实新闻</Link>
        </div>
      </section>

      <section className="stats-grid" aria-label="数据覆盖">
        <div className="stat-card">
          <span className="stat-label">真实新闻记录</span>
          <strong className="stat-value">{formatNumber(stats.news_total)}</strong>
          <span className="stat-note">国家统计局与中国新闻网 · feed 摘要</span>
        </div>
        <div className="stat-card">
          <span className="stat-label">FinCUGE 真实推理</span>
          <strong className="stat-value">{formatNumber(analysis.task_success_count)}</strong>
          <span className="stat-note">任务完成数，不是准确率</span>
        </div>
        <div className="stat-card">
          <span className="stat-label">BGE 新闻索引</span>
          <strong className="stat-value">{retrieval.dimensions} 维</strong>
          <span className="stat-note">{retrieval.n_documents} 条 · CPU · {retrieval.current ? "当前版本" : "需更新"}</span>
        </div>
        <div className="stat-card">
          <span className="stat-label">已复核事件</span>
          <strong className="stat-value">{events.length}</strong>
          <span className="stat-note">候选不自动合并为事实事件</span>
        </div>
      </section>

      <div className="alert alert-info">
        当前覆盖 {formatNumber(stats.news_total)} 条已采集材料，最新原始发布时间为 {formatDate(stats.latest_published_at)}。
        模型评估仍为 <strong>{analysis.evaluation_status}</strong>，Macro-F1 为 <strong>{analysis.macro_f1 ?? "未标注"}</strong>。
      </div>

      <section className="section">
        <div className="section-header">
          <div>
            <h2>最新财经信息</h2>
            <p>按原始发布时间排序，正文或可用摘要与来源同时展示。</p>
          </div>
          <Link href="/news" className="section-link">查看全部新闻 →</Link>
        </div>
        <div className="news-list">
          {latest.items.map((news) => <NewsCard key={news.news_id} news={news} />)}
        </div>
      </section>

      <section className="section">
        <div className="section-header">
          <div>
            <h2>主题与事件</h2>
            <p>主题数量只描述当前样本，不能解释为市场热度。</p>
          </div>
          <Link href="/topics" className="section-link">进入主题中心 →</Link>
        </div>
        <div className="topic-grid">
          {topics.map((topic) => (
            <Link href={`/topics/${topic.topic_id}`} className="topic-card" key={topic.topic_id}>
              <h3>{topic.canonical_name}</h3>
              <span className="topic-count">{topic.news_count}</span>
              <p>条相关新闻 · {topic.event_count} 个已复核事件</p>
              <StatusBadge status={topic.event_count ? "confirmed" : "candidate"} />
            </Link>
          ))}
        </div>
      </section>
    </>
  );
}
