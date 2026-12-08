import { EmptyState } from "../../components/EmptyState";
import { EvaluationWorkspace } from "../../components/EvaluationWorkspace";
import {
  apiFetch,
  type AkShareSourceView,
  type EvaluationQueueResponse,
  type EvaluationReport,
  type SimulatedEvaluationReport,
} from "../../lib/api";

export const dynamic = "force-dynamic";

export default async function EvaluationPage({ searchParams }: {
  searchParams: Promise<{ feed_id?: string }>;
}) {
  const { feed_id = "" } = await searchParams;
  const params = new URLSearchParams({ limit: "30" });
  if (feed_id) params.set("feed_id", feed_id);
  const [queue, metrics, simulated, akshareSources] = await Promise.all([
    apiFetch<EvaluationQueueResponse>(`/api/finsight/evaluation/queue?${params}`),
    apiFetch<EvaluationReport>("/api/finsight/evaluation/metrics"),
    apiFetch<SimulatedEvaluationReport>("/api/finsight/evaluation/simulated/report"),
    apiFetch<AkShareSourceView[]>("/api/finsight/sources/akshare"),
  ]);

  return (
    <>
      <div className="page-title">
        <h1>人工评估工作台</h1>
        <p>模型输出只作对照，人工标签独立填写。未评审时不计算准确率，不为了验收自动生成金标。</p>
      </div>
      <form className="form-inline" method="get">
        <select className="select" name="feed_id" defaultValue={feed_id} aria-label="评审来源筛选">
          <option value="">全部来源</option>
          <option value="stats_zxfb">国家统计局·数据发布</option>
          <option value="stats_sjjd">国家统计局·数据解读</option>
          <option value="chinanews_finance">中国新闻网·财经</option>
          <option value="eastmoney_stock_news">东方财富·个股新闻</option>
          {akshareSources.filter((source) => source.supported).map((source) => (
            <option value={source.feed_id} key={source.feed_id}>{source.name}</option>
          ))}
        </select>
        <button className="button" type="submit">加载固定队列</button>
      </form>
      <section className="stats-grid">
        <div className="stat-card"><span className="stat-label">当前队列</span><strong className="stat-value">{queue.total}</strong><span className="stat-note">本页显示 {queue.items.length} 条</span></div>
        <div className="stat-card"><span className="stat-label">已提交评审</span><strong className="stat-value">{queue.reviewed_count}</strong><span className="stat-note">按当前正文版本</span></div>
        <div className="stat-card"><span className="stat-label">待复核 / 过期</span><strong className="stat-value">{queue.needs_review_count} / {queue.stale_review_count}</strong><span className="stat-note">不计入准确率</span></div>
        <div className="stat-card"><span className="stat-label">分析不完整</span><strong className="stat-value">{queue.incomplete_count}</strong><span className="stat-note">不进入评审指标</span></div>
      </section>
      <div className="alert alert-info">
        建议固定三个 feed 各取 10 条，不因模型答案挑样本。只根据当前 feed 摘要判断，不用外部事实补写标签。
      </div>
      {queue.items.length ? (
        <EvaluationWorkspace initialItems={queue.items} initialMetrics={metrics} initialSimulated={simulated} />
      ) : (
        <EmptyState title="当前筛选没有可评审记录" detail="三项当前正文分析完成后才会进入队列；缺失不会由系统补齐。" limitations={queue.limitations} />
      )}
    </>
  );
}
