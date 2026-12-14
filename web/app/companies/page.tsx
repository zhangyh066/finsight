import { CompanyWorkspace } from "../../components/CompanyWorkspace";
import { EmptyState } from "../../components/EmptyState";
import { NewsCard } from "../../components/NewsCard";
import {
  apiFetch,
  type CompanyNewsResponse,
  type CompanyWatchItem,
} from "../../lib/api";

export const dynamic = "force-dynamic";

const matchLabels = {
  company_name: "企业名称直接命中",
  stock_code: "股票代码直接命中",
  upstream_only: "仅上游查询关联 · 未直接命中",
};

export default async function CompaniesPage({ searchParams }: {
  searchParams: Promise<{ code?: string }>;
}) {
  const { code } = await searchParams;
  const companies = await apiFetch<CompanyWatchItem[]>("/api/finsight/companies?include_disabled=true");
  const selected = companies.find((company) => company.stock_code === code);
  const result = selected
    ? await apiFetch<CompanyNewsResponse>(`/api/finsight/companies/${selected.stock_code}/news?limit=100`)
    : null;

  return (
    <>
      <div className="page-title">
        <h1>企业监控</h1>
        <p>添加关注企业，集中查看近期新闻、标题情绪和原始链接。</p>
      </div>
      <CompanyWorkspace companies={companies} selectedCode={selected?.stock_code} />
      {selected && result && (
        <section className="section company-news-section">
          <div className="section-header">
            <div>
              <span className="eyebrow">{selected.company_id}</span>
              <h2>{selected.display_name} · 关联新闻</h2>
              <p>共 {result.total} 条；停用监控后仍保留历史新闻。</p>
            </div>
          </div>
          {result.items.length ? (
            <div className="company-news-list">
              {result.items.map((item) => (
                <div className="company-news-item" key={`${item.company_id}:${item.news_id}`}>
                  <div className={`association-badge association-${item.match_type}`}>
                    {matchLabels[item.match_type]}{item.matched_alias ? ` · ${item.matched_alias}` : ""}
                  </div>
                  <NewsCard news={item.news} />
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="当前没有关联新闻" detail="请先采集该公司的近期新闻。" />
          )}
        </section>
      )}
    </>
  );
}
