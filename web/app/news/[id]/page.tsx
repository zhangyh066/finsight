import Link from "next/link";
import { StatusBadge } from "../../../components/StatusBadge";
import { apiFetch, type NewsAnalysisResponse, type NewsItem } from "../../../lib/api";
import { formatConfidence, formatDate } from "../../../lib/format";

export const dynamic = "force-dynamic";

const taskNames = {
  emotion: "情绪分类",
  newscat: "新闻领域分类",
  entity: "事件主体抽取",
};

export default async function NewsDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const [news, analysis] = await Promise.all([
    apiFetch<NewsItem>(`/api/finsight/news/${id}`),
    apiFetch<NewsAnalysisResponse>(`/api/finsight/news/${id}/analysis`),
  ]);

  return (
    <>
      <div className="page-title">
        <Link href="/news" className="section-link">← 返回新闻中心</Link>
        <h1 className="mt-2">{news.title}</h1>
        <p>{news.publisher} · {formatDate(news.published_at)}</p>
      </div>
      <div className="two-column">
        <div>
          <section className="card">
            <div className="section-header">
              <h2>原始材料</h2>
              <StatusBadge status={news.content_scope === "excerpt" ? "partial" : news.processing_status} />
            </div>
            <p className="small muted">以下内容来自来源 feed，模型生成内容不会覆盖原文。</p>
            <div className="content-box">{news.content || "仅有元数据与原始链接。"}</div>
            <div className="news-actions">
              <a href={news.original_url} target="_blank" rel="noreferrer" className="text-link">打开原始来源 ↗</a>
              <span className="small muted">{news.content_scope} · {news.content_rights}</span>
            </div>
          </section>
          <section className="card mt-3">
            <h2>FinCUGE 模型分析</h2>
            <p className="small muted">仅描述输入文本，不构成经营事实、股价预测或投资建议。</p>
            <div className="three-column mt-2">
              {analysis.items.map((item) => (
                <div className="topic-card" key={item.analysis_id}>
                  <div className="news-meta">
                    <h3>{taskNames[item.task]}</h3>
                    <StatusBadge status={item.decision ?? item.status} />
                  </div>
                  <p className="news-title">{item.answer ?? "未形成有效输出"}</p>
                  <p>置信度：{formatConfidence(item.confidence)}</p>
                  <p>耗时：{item.wall_ms === null ? "未提供" : `${item.wall_ms} ms`}</p>
                  <p className="code">adapter {item.adapter_version}</p>
                  <p className="code">request {item.request_id}</p>
                  {item.flags.length > 0 && <p className="small muted">{item.flags.join(" · ")}</p>}
                </div>
              ))}
            </div>
            {!analysis.items.length && <p className="alert alert-warning">当前没有匹配此正文版本的模型结果。</p>}
          </section>
        </div>
        <aside className="card">
          <h2>来源与处理记录</h2>
          <dl className="detail-grid">
            <div className="detail-item"><dt>news_id</dt><dd className="code">{news.news_id}</dd></div>
            <div className="detail-item"><dt>来源类型</dt><dd>{news.source_type}</dd></div>
            <div className="detail-item"><dt>feed</dt><dd>{news.feed_id}</dd></div>
            <div className="detail-item"><dt>采集时间</dt><dd>{formatDate(news.collected_at)}</dd></div>
            <div className="detail-item"><dt>处理状态</dt><dd>{news.processing_status}</dd></div>
            <div className="detail-item"><dt>重复关联</dt><dd>{news.duplicate_of ?? "无"}</dd></div>
          </dl>
          <h3 className="mt-3">内容哈希</h3>
          <p className="code">{news.content_hash ?? "无"}</p>
          <h3 className="mt-3">限制说明</h3>
          <ul className="plain-list">
            {news.limitations.map((item) => <li key={item}>{item}</li>)}
            {analysis.limitations.map((item) => <li key={item}>{item}</li>)}
          </ul>
        </aside>
      </div>
    </>
  );
}
