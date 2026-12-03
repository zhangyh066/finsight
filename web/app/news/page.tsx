import { EmptyState } from "../../components/EmptyState";
import { NewsCard } from "../../components/NewsCard";
import { apiFetch, type NewsListResponse } from "../../lib/api";

export const dynamic = "force-dynamic";

export default async function NewsPage({ searchParams }: {
  searchParams: Promise<{ q?: string; source_id?: string }>;
}) {
  const { q = "", source_id = "" } = await searchParams;
  const params = new URLSearchParams({ limit: "30" });
  if (q) params.set("q", q);
  if (source_id) params.set("source_id", source_id);
  const result = await apiFetch<NewsListResponse>(`/api/finsight/news?${params}`);

  return (
    <>
      <div className="page-title">
        <span className="eyebrow">NEWS CENTER</span>
        <h1>财经新闻中心</h1>
        <p>搜索当前已采集材料，正文以 feed 摘要或必要片段为主，不代表完整正文。</p>
      </div>
      <form className="form-inline" method="get">
        <input className="input" type="search" name="q" defaultValue={q} placeholder="搜索标题或 feed 内容，例如：人工智能" aria-label="搜索新闻" />
        <select className="select" name="source_id" defaultValue={source_id} aria-label="来源筛选">
          <option value="">全部来源</option>
          <option value="stats_gov_cn">国家统计局</option>
          <option value="chinanews">中国新闻网</option>
        </select>
        <button className="button" type="submit">检索</button>
      </form>
      <div className="section-header">
        <p>找到 {result.total} 条记录，当前显示 {result.items.length} 条。</p>
        <span className="small muted">结果只覆盖已配置来源，不代表全网新闻。</span>
      </div>
      {result.items.length ? (
        <div className="news-list">
          {result.items.map((news) => <NewsCard key={news.news_id} news={news} />)}
        </div>
      ) : (
        <EmptyState title="没有找到匹配材料" detail="请更换关键词或来源。缺失不会由系统生成新闻补齐。" limitations={result.limitations} />
      )}
    </>
  );
}
