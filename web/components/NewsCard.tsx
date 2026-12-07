import Link from "next/link";
import type { NewsItem } from "../lib/api";
import { formatDate } from "../lib/format";
import { StatusBadge } from "./StatusBadge";

export function NewsCard({ news, showContent = true }: { news: NewsItem; showContent?: boolean }) {
  return (
    <article className="news-card" data-news-id={news.news_id}>
      <div className="news-card-topline">
        <div className="news-meta">
          <span className="source-name">{news.publisher}</span>
          <span>{formatDate(news.published_at)}</span>
          <StatusBadge status={news.content_scope === "excerpt" ? "partial" : news.processing_status} />
        </div>
        <span className="feed-id">{news.news_id}</span>
      </div>
      <h2 className="news-title">
        <Link href={`/news/${encodeURIComponent(news.news_id)}`}>{news.title}</Link>
      </h2>
      {showContent && <p className="news-excerpt">{news.content || "当前仅有元数据与原始链接。"}</p>}
      <div className="news-actions">
        <Link href={`/news/${encodeURIComponent(news.news_id)}`} className="text-link">查看材料与模型分析</Link>
        <a href={news.original_url} target="_blank" rel="noreferrer" className="text-link muted-link">
          核对原始发布
        </a>
      </div>
    </article>
  );
}
