"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import type {
  AnalysisStats,
  CollectionRun,
  MaintenanceReport,
  RetrievalStatus,
} from "../lib/api";
import { formatDate } from "../lib/format";
import { StatusBadge } from "./StatusBadge";

type Operation = "collect" | "refresh" | "index";

export function NewsOperations({ analysis, retrieval }: {
  analysis: AnalysisStats;
  retrieval: RetrievalStatus;
}) {
  const router = useRouter();
  const [stockCode, setStockCode] = useState("300750");
  const [busy, setBusy] = useState<Operation | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function execute(operation: Operation) {
    setBusy(operation);
    setMessage("");
    setError("");
    const target = operation === "collect"
      ? "/api/stock-news"
      : operation === "refresh" ? "/api/maintenance" : "/api/retrieval";
    try {
      const response = await fetch(target, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: operation === "collect" ? JSON.stringify({ stock_code: stockCode, limit: 100 }) : "{}",
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || `请求失败（${response.status}）`);
      if (operation === "collect") {
        const run = payload as CollectionRun;
        if (run.status === "error") throw new Error(run.errors.join("；") || "个股新闻采集失败");
        setMessage(`采集完成：返回 ${run.fetched_count} 条，新增 ${run.inserted_count} 条，已有 ${run.unchanged_count} 条。请继续执行完整处理，让新新闻进入模型和索引。`);
      } else if (operation === "refresh") {
        const report = payload as MaintenanceReport;
        if (!report.completed) {
          const failed = report.steps.find((step) => step.status === "error");
          throw new Error(failed?.error || "处理未完成，后续步骤已停止");
        }
        setMessage(`完整处理已完成：${report.steps.map((step) => step.name).join(" → ")}。事件候选仍需人工复核。`);
      } else {
        const status = payload as RetrievalStatus;
        if (!status.current) throw new Error("索引仍不是当前版本，请检查构建结果");
        setMessage(`索引已更新：${status.n_documents} 条新闻，${status.dimensions} 维。现在可以重新使用 Agent 检索。`);
      }
      router.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "操作失败，请查看 API 日志");
      router.refresh();
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="card operations-panel" aria-labelledby="operations-title">
      <div className="section-header">
        <div>
          <span className="eyebrow">真实数据流水线</span>
          <h2 id="operations-title">采集、FinCUGE 与新闻索引</h2>
        </div>
        <StatusBadge status={retrieval.current ? "available" : retrieval.snapshot_complete ? "partial" : "stale"} />
      </div>
      <div className="operations-status">
        <span><strong>{analysis.fully_analyzed_news_count}/{analysis.news_total}</strong> 条已完成三项模型分析</span>
        <span><strong>{analysis.unanalyzed_news_count + analysis.partially_analyzed_news_count}</strong> 条待处理</span>
        <span><strong>{retrieval.n_documents}</strong> 条索引 · {retrieval.current ? "当前版本" : retrieval.snapshot_complete ? "历史快照可查询" : "需要重建"}</span>
        {!retrieval.current && retrieval.snapshot_created_at && <span>快照构建于 {formatDate(retrieval.snapshot_created_at)}</span>}
      </div>
      <div className="operations-grid">
        <div>
          <label className="field-label" htmlFor="stock-code">AKShare 个股新闻实验源</label>
          <div className="form-inline">
            <input
              className="input stock-code-input"
              id="stock-code"
              value={stockCode}
              onChange={(event) => setStockCode(event.target.value)}
              pattern="[0-9]{6}"
              maxLength={6}
              inputMode="numeric"
              aria-label="六位股票代码"
            />
            <button className="button" type="button" disabled={busy !== null || !/^\d{6}$/.test(stockCode)} onClick={() => void execute("collect")}>
              {busy === "collect" ? "正在采集…" : "采集个股新闻"}
            </button>
          </div>
          <p className="small muted">默认宁德时代 300750。保留真实文章来源与链接，只保存上游摘要片段，不代表全文授权。</p>
          <Link href="/companies" className="section-link">管理关注列表与多公司串行采集 →</Link>
        </div>
        <div className="operations-actions">
          <button className="button button-accent" type="button" disabled={busy !== null} onClick={() => void execute("refresh")}>
            {busy === "refresh" ? "正在执行完整处理…" : "完成待处理新闻"}
          </button>
          <button className="button button-secondary" type="button" disabled={busy !== null} onClick={() => void execute("index")}>
            {busy === "index" ? "正在重建…" : "仅重建新闻索引"}
          </button>
          <p className="small muted">完整处理依次执行 FinCUGE、BGE 索引、主题与事件候选。采集变化后，最后成功快照可带时效标记查询；事件候选更新仍要求当前索引。</p>
        </div>
      </div>
      {busy && <p className="loading">操作正在执行，请勿重复提交。耗时取决于待分析数量和本地模型。</p>}
      {message && <div className="alert alert-info">{message}</div>}
      {error && <div className="alert alert-error"><strong>操作未完成</strong><p>{error}</p></div>}
    </section>
  );
}
