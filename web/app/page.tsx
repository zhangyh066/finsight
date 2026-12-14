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
          <h1>读懂公司近期<br />发生了什么。</h1>
          <p>
            输入六位股票代码，FinSight 自动汇总近期新闻和公司公告。
            FinCUGE 为每条新闻分析标题情绪，你可以按时间、情绪和来源直接阅读。
          </p>
          <div className="hero-actions">
            <Link href="/research" className="button button-accent">开始公司研究</Link>
            <Link href="/news" className="button button-secondary">浏览财经新闻</Link>
          </div>
        </div>
        <div className="evidence-proof">
          <div className="proof-chain" aria-label="新闻研究流程">
            <span>近期新闻</span><i aria-hidden="true" /><span>标题情绪</span><i aria-hidden="true" /><span>原文链接</span>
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
                <span>一条新闻，完整读懂</span>
                <strong>标题情绪、领域分类、事件主体与来源摘要。</strong>
                <p>打开新闻即可查看 FinCUGE 的分析结果。</p>
              </div>
              <div className="proof-links">
                <Link href={`/news/${encodeURIComponent(sample.news_id)}`}>查看材料与模型分析</Link>
                <a href={sample.original_url} target="_blank" rel="noreferrer">核对原始发布</a>
              </div>
              <span className="proof-id">{sample.news_id}</span>
            </>
          ) : (
            <div className="proof-boundary">
              <span>新闻库还是空的</span>
              <strong>从一次公司研究开始，自动获取近期新闻。</strong>
              <Link href="/research">开始公司研究</Link>
            </div>
          )}
        </div>
      </section>

      <section className="ledger" aria-label="新闻库概况">
        <div className="section-header">
          <div>
            <h2>你的财经新闻库</h2>
            <p>持续积累公司新闻、官方公告和财经频道内容。</p>
          </div>
          <span className="small muted">最近发布：{formatDate(stats.latest_published_at)}</span>
        </div>
        <div className="stats-grid">
          <div className="stat-card">
            <span className="stat-label">新闻与公告</span>
            <strong className="stat-value">{formatNumber(stats.news_total)}</strong>
            <span className="stat-note">来源与发布时间</span>
          </div>
          <div className="stat-card">
            <span className="stat-label">FinCUGE 分析结果</span>
            <strong className="stat-value">{formatNumber(analysis.task_success_count)}</strong>
            <span className="stat-note">标题情绪、领域与主体</span>
          </div>
          <div className="stat-card">
            <span className="stat-label">可检索新闻</span>
            <strong className="stat-value">{formatNumber(retrieval.n_documents)}</strong>
            <span className="stat-note">{retrieval.current ? "索引已更新" : "索引待更新"}</span>
          </div>
          <div className="stat-card">
            <span className="stat-label">事件档案</span>
            <strong className="stat-value">{formatNumber(events.length)}</strong>
            <span className="stat-note">跨新闻时间线</span>
          </div>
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
            <EmptyState title="还没有新闻" detail="开始一次公司研究，即可获取近期新闻。" />
          )}
        </section>

        <aside className="section home-topics">
          <div className="section-header">
            <div>
              <h2>主题与事件</h2>
              <p>从主题进入相关新闻与事件时间线。</p>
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
                <p>条相关新闻，{topic.event_count} 个事件档案</p>
                <StatusBadge status={topic.event_count ? "confirmed" : "candidate"} />
              </Link>
            ))}
          </div>
        </aside>
      </div>
    </>
  );
}
