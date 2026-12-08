import Link from "next/link";
import { EmptyState } from "../components/EmptyState";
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
    apiFetch<NewsListResponse>("/api/finsight/news?limit=5"),
    apiFetch<TopicSummary[]>("/api/finsight/topics"),
    apiFetch<EventDetail[]>("/api/finsight/events"),
  ]);
  const sample = latest.items[0];

  return (
    <>
      <section className="home-hero">
        <div className="hero-copy">
          <h1>读懂财经信息，<br />从证据开始。</h1>
          <p>
            FinSight 把新闻原文、模型分析和事件复核分开放置。
            你得到的不只是一个答案，还有它来自哪里、能证明什么，以及还缺少什么。
          </p>
          <div className="hero-actions">
            <Link href="/research" className="button button-accent">打开证据研究板</Link>
            <Link href="/news" className="button button-secondary">查看新闻底账</Link>
          </div>
        </div>
        <div className="evidence-proof">
          <div className="proof-chain" aria-label="证据处理环节">
            <span>原始材料</span><i aria-hidden="true" /><span>模型分析</span><i aria-hidden="true" /><span>人工复核</span>
          </div>
          {sample ? (
            <>
              <span className="proof-label">一条真实材料</span>
              <h2>{sample.title}</h2>
              <dl className="proof-meta">
                <div><dt>发布来源</dt><dd>{sample.publisher}</dd></div>
                <div><dt>发布时间</dt><dd>{formatDate(sample.published_at)}</dd></div>
                <div><dt>材料范围</dt><dd>{sample.content_scope === "excerpt" ? "feed 摘要或必要片段" : "仅元数据"}</dd></div>
              </dl>
              <div className="proof-boundary">
                <span>这条材料能证明什么？</span>
                <strong>只证明 {sample.publisher} 在该时间发布了这段内容。</strong>
                <p>模型情绪、相似报道和企业实际经营状况，需要分别核查。</p>
              </div>
              <div className="proof-links">
                <Link href={`/news/${encodeURIComponent(sample.news_id)}`}>查看材料与模型分析</Link>
                <a href={sample.original_url} target="_blank" rel="noreferrer">核对原始发布</a>
              </div>
              <span className="proof-id">{sample.news_id}</span>
            </>
          ) : (
            <div className="proof-boundary">
              <span>当前没有可展示的新闻材料</span>
              <strong>缺少数据时，FinSight 不生成替代内容。</strong>
              <Link href="/news">前往新闻底账</Link>
            </div>
          )}
        </div>
      </section>

      <section className="ledger" aria-label="数据覆盖">
        <div className="section-header">
          <div>
            <h2>采集底账</h2>
            <p>只描述当前数据库，不代表全网信息或市场热度。</p>
          </div>
          <span className="small muted">最新原始发布时间：{formatDate(stats.latest_published_at)}</span>
        </div>
        <div className="stats-grid">
          <div className="stat-card">
            <span className="stat-label">已采集新闻</span>
            <strong className="stat-value">{formatNumber(stats.news_total)}</strong>
            <span className="stat-note">真实记录，包含摘要或必要片段</span>
          </div>
          <div className="stat-card">
            <span className="stat-label">模型完成任务</span>
            <strong className="stat-value">{formatNumber(analysis.task_success_count)}</strong>
            <span className="stat-note">累计调用结果，不是分类准确率</span>
          </div>
          <div className="stat-card">
            <span className="stat-label">新闻向量索引</span>
            <strong className="stat-value">{formatNumber(retrieval.n_documents)}</strong>
            <span className="stat-note">{retrieval.dimensions} 维 · {retrieval.current ? "当前版本" : "需要更新"}</span>
          </div>
          <div className="stat-card">
            <span className="stat-label">已复核事件</span>
            <strong className="stat-value">{formatNumber(events.length)}</strong>
            <span className="stat-note">候选不会自动合并为事实事件</span>
          </div>
        </div>
        <div className="alert alert-info">
          模型评估状态为 <strong>{analysis.evaluation_status}</strong>，Macro-F1 为 <strong>{analysis.macro_f1 ?? "未标注"}</strong>。
          采集数量、模型调用次数和相似度都不能替代人工评估。
        </div>
      </section>

      <div className="home-layout">
        <section className="section home-latest">
          <div className="section-header">
            <div>
              <h2>最新财经材料</h2>
              <p>按原始发布时间排序，同时保留来源和原始链接。</p>
            </div>
            <Link href="/news" className="section-link">查看全部新闻</Link>
          </div>
          {latest.items.length ? (
            <div className="news-list">
              {latest.items.map((news) => <NewsCard key={news.news_id} news={news} />)}
            </div>
          ) : (
            <EmptyState title="当前没有新闻材料" detail="请先检查采集服务和数据来源；系统不会生成新闻补齐页面。" />
          )}
        </section>

        <aside className="section home-topics">
          <div className="section-header">
            <div>
              <h2>主题与事件</h2>
              <p>主题关联不等于事件关联。</p>
            </div>
            <Link href="/topics" className="section-link">全部主题</Link>
          </div>
          <div className="topic-grid">
            {topics.slice(0, 6).map((topic) => (
              <Link href={`/topics/${topic.topic_id}`} className="topic-card" key={topic.topic_id}>
                <div className="topic-card-heading">
                  <h3>{topic.canonical_name}</h3>
                  <span className="topic-count">{topic.news_count}</span>
                </div>
                <p>条相关新闻，{topic.event_count} 个已复核事件</p>
                <StatusBadge status={topic.event_count ? "confirmed" : "candidate"} />
              </Link>
            ))}
          </div>
        </aside>
      </div>
    </>
  );
}
