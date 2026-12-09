"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import type { CompanyCollectionBatch, CompanyWatchItem } from "../lib/api";
import { StatusBadge } from "./StatusBadge";

export function CompanyWorkspace({ companies, selectedCode }: {
  companies: CompanyWatchItem[];
  selectedCode?: string;
}) {
  const router = useRouter();
  const [stockCode, setStockCode] = useState("300750");
  const [displayName, setDisplayName] = useState("宁德时代");
  const [limit, setLimit] = useState(10);
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function request(path: string, method: string, body: object) {
    const response = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `请求失败（${response.status}）`);
    return payload;
  }

  async function register() {
    setBusy("register");
    setMessage("");
    setError("");
    try {
      const company = await request("/api/companies", "PUT", {
        stock_code: stockCode,
        display_name: displayName,
      }) as CompanyWatchItem;
      setMessage(`${company.display_name}（${company.stock_code}）已加入或恢复监控。企业名称用于原文匹配，不代表 EFDW 核验。`);
      router.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "企业保存失败");
    } finally {
      setBusy("");
    }
  }

  async function disable(code: string) {
    setBusy(`disable:${code}`);
    setMessage("");
    setError("");
    try {
      await request("/api/companies", "DELETE", { stock_code: code });
      setMessage(`${code} 已移出监控；历史新闻和企业关联仍保留，可随时恢复。`);
      router.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "停用失败");
    } finally {
      setBusy("");
    }
  }

  async function collect(code?: string) {
    const operation = code ? `collect:${code}` : "collect:all";
    setBusy(operation);
    setMessage("");
    setError("");
    try {
      const batch = await request("/api/company-collections", "POST", {
        stock_code: code ?? null,
        limit,
      }) as CompanyCollectionBatch;
      if (batch.status === "error") throw new Error(batch.errors.join("；") || "批量采集失败");
      setMessage(`已串行处理 ${batch.company_count} 家企业：新增 ${batch.inserted_count} 条，已有 ${batch.unchanged_count} 条，失败 ${batch.failed_count} 家。${batch.failed_count ? "部分来源失败，未中断其他企业。" : ""}`);
      router.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "采集失败");
      router.refresh();
    } finally {
      setBusy("");
    }
  }

  return (
    <section className="card company-controls" aria-labelledby="company-controls-title">
      <div className="section-header">
        <div>
          <span className="eyebrow">多公司关注与批量采集</span>
          <h2 id="company-controls-title">企业关注列表</h2>
        </div>
        <span className="small muted">{companies.filter((company) => company.enabled).length} 家启用</span>
      </div>
      <div className="company-register">
        <div>
          <label className="field-label" htmlFor="company-code">六位股票代码</label>
          <input className="input" id="company-code" value={stockCode} onChange={(event) => setStockCode(event.target.value)} maxLength={6} inputMode="numeric" />
        </div>
        <div>
          <label className="field-label" htmlFor="company-name">企业名称（原文匹配别名）</label>
          <input className="input" id="company-name" value={displayName} onChange={(event) => setDisplayName(event.target.value)} maxLength={100} />
        </div>
        <button className="button" type="button" disabled={busy !== "" || !/^\d{6}$/.test(stockCode) || !displayName.trim()} onClick={() => void register()}>
          {busy === "register" ? "正在保存…" : "加入或恢复监控"}
        </button>
      </div>
      <div className="company-collection-controls">
        <label className="field-label" htmlFor="company-limit">每家企业本次最多采集</label>
        <input className="input company-limit" id="company-limit" type="number" min={1} max={100} value={limit} onChange={(event) => setLimit(Math.max(1, Math.min(100, Number(event.target.value) || 1)))} />
        <button className="button button-accent" type="button" disabled={busy !== "" || !companies.some((company) => company.enabled)} onClick={() => void collect()}>
          {busy === "collect:all" ? "正在逐家采集…" : "串行采集全部关注企业"}
        </button>
        <Link href="/news" className="button button-secondary">采集后完成模型与索引</Link>
      </div>
      {busy && <p className="loading">正在执行，请勿重复提交。多家企业按顺序请求，不并发调用上游。</p>}
      {message && <div className="alert alert-info">{message}</div>}
      {error && <div className="alert alert-error"><strong>操作未完成</strong><p>{error}</p></div>}

      <div className="company-list">
        {companies.map((company) => (
          <article className={`company-row${selectedCode === company.stock_code ? " selected" : ""}`} key={company.company_id}>
            <div className="company-identity">
              <div className="news-meta">
                <StatusBadge status={company.enabled ? "available" : "missing"} />
                {company.name_source === "stock_code" && <span className="chip">名称待补充</span>}
              </div>
              <h3>{company.display_name}</h3>
              <span className="code">{company.company_id}</span>
            </div>
            <div className="company-count"><strong>{company.news_count}</strong><span>条关联新闻</span></div>
            <div className="company-actions">
              <Link className="text-link" href={`/research?code=${company.stock_code}`}>生成研究简报</Link>
              <Link className="text-link" href={`/companies?code=${company.stock_code}`}>查看关联</Link>
              <button className="text-link text-button" type="button" onClick={() => { setStockCode(company.stock_code); setDisplayName(company.display_name); }}>编辑名称</button>
              {company.enabled && (
                <button className="text-link text-button" type="button" disabled={busy !== ""} onClick={() => void collect(company.stock_code)}>
                  {busy === `collect:${company.stock_code}` ? "采集中…" : "采集该企业"}
                </button>
              )}
              {company.enabled ? (
                <button className="text-link text-button danger-link" type="button" disabled={busy !== ""} onClick={() => void disable(company.stock_code)}>移出监控</button>
              ) : (
                <button className="text-link text-button" type="button" onClick={() => { setStockCode(company.stock_code); setDisplayName(company.display_name); }}>使用上方表单恢复</button>
              )}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
