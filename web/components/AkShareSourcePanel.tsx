"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import type { AkShareSourceView, CollectionRun, SchedulerStatus } from "../lib/api";
import { StatusBadge } from "./StatusBadge";

export function AkShareSourcePanel({ sources, scheduler }: {
  sources: AkShareSourceView[];
  scheduler: SchedulerStatus;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function collect(feedId: string) {
    setBusy(feedId);
    setMessage("");
    setError("");
    try {
      const response = await fetch("/api/akshare-collections", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ feed_id: feedId, limit: 20 }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || `请求失败（${response.status}）`);
      const run = payload as CollectionRun;
      if (run.status === "error") throw new Error(run.errors.join("；") || "频道采集失败");
      setMessage(`${feedId}：新增 ${run.inserted_count} 条，已有 ${run.unchanged_count} 条${run.status === "partial" ? "；部分记录未通过校验，详见采集日志" : ""}。新记录需完成模型和索引维护。`);
      router.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "频道采集失败");
    } finally {
      setBusy("");
    }
  }

  return (
    <section className="card source-panel">
      <div className="section-header">
        <div><span className="eyebrow">多源资讯</span><h2>AKShare 频道</h2></div>
        <StatusBadge status={scheduler.running ? "available" : scheduler.enabled ? "partial" : "missing"} />
      </div>
      <p className="small muted">调度{scheduler.enabled ? "已配置" : "未启用"} · {scheduler.feed_ids.length} 个来源（含 RSS 与关注企业） · 累计 {scheduler.run_count} 批。手动采集逐频道执行，不并发请求。</p>
      <div className="source-grid">
        {sources.map((source) => (
          <article className="source-card" key={source.feed_id}>
            <div className="news-meta"><strong>{source.name}</strong><StatusBadge status={source.supported ? "available" : "missing"} /></div>
            <span className="code">{source.method}</span>
            <p className="small muted">{source.limitations[0]}</p>
            <button className="button button-secondary" type="button" disabled={!source.supported || busy !== ""} onClick={() => void collect(source.feed_id)}>
              {busy === source.feed_id ? "正在采集…" : "采集最多 20 条"}
            </button>
          </article>
        ))}
      </div>
      {message && <div className="alert alert-info">{message}</div>}
      {error && <div className="alert alert-error">{error}</div>}
    </section>
  );
}
