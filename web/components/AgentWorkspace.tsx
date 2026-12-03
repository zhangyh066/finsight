"use client";

import { useState } from "react";
import type { AgentResponse } from "../lib/api";
import { formatDate } from "../lib/format";
import { StatusBadge } from "./StatusBadge";

const samples = [
  "最近一周人工智能产业有哪些重要变化？",
  "国家统计局1—10月份工业企业利润有哪些相关事件？",
  "宁德时代近期经营怎么样？",
  "对比 news:35115cbe617693537a336f35 和 news:374901790bbfa15db76972f1",
];

export function AgentWorkspace() {
  const [question, setQuestion] = useState(samples[1]);
  const [response, setResponse] = useState<AgentResponse | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function ask(value: string) {
    if (!value.trim()) {
      setError("请输入需要研究的问题。");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const result = await fetch("/api/agent", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: value, top_k: 3 }),
      });
      const payload = await result.json();
      if (!result.ok) throw new Error(payload.error || `请求失败（${result.status}）`);
      setResponse(payload as AgentResponse);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "请求失败，请稍后重试。");
      setResponse(null);
    } finally {
      setLoading(false);
    }
  }

  const facts = response?.claims.filter((claim) => claim.claim_type === "fact") ?? [];
  const statements = response?.claims.filter((claim) => claim.claim_type === "source_statement") ?? [];
  const unknownClaims = response?.claims.filter((claim) => claim.claim_type === "unknown") ?? [];

  return (
    <>
      <form className="agent-form" onSubmit={(event) => { event.preventDefault(); void ask(question); }}>
        <label className="field-label" htmlFor="agent-question">研究问题</label>
        <textarea
          id="agent-question"
          className="textarea"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="询问新闻、事件、主题或两条材料的差异"
          maxLength={2000}
        />
        <div className="news-actions">
          <span className="small muted">最多 4 次工具调用 · 不使用外部 LLM</span>
          <button className="button button-accent" type="submit" disabled={loading}>
            {loading ? "正在检索证据…" : "获取有来源的回答"}
          </button>
        </div>
        <div className="sample-questions">
          {samples.map((sample) => (
            <button className="sample-button" type="button" key={sample} onClick={() => { setQuestion(sample); void ask(sample); }}>
              {sample.length > 25 ? `${sample.slice(0, 25)}…` : sample}
            </button>
          ))}
        </div>
      </form>
      {loading && <p className="loading">正在调用新闻与事件工具，不会生成无依据答案。</p>}
      {error && <div className="alert alert-error">{error}</div>}
      {response && (
        <section className="answer-box">
          <div className="section-header">
            <div>
              <span className="eyebrow">RESEARCH ANSWER</span>
              <h2>研究回答</h2>
            </div>
            <StatusBadge status={response.status} />
          </div>
          <p>{response.direct_answer}</p>
          <p className="small muted">会话 <span className="code">{response.session_id}</span> · {formatDate(response.created_at)}</p>
          <div className="alert alert-info">
            查询范围：{response.coverage.scope} · 结果 {response.coverage.result_count} 条证据 ·
            词法命中 {response.coverage.lexical_hit_count ?? "不适用"} ·
            最高语义分 {response.coverage.max_semantic_score?.toFixed(3) ?? "不适用"}
          </div>

          {facts.length > 0 && (
            <section className="section">
              <h2>数据库事实</h2>
              {facts.map((claim) => (
                <div className="claim" key={claim.claim_id}>
                  <span className="claim-type">fact · {claim.rule_id}</span>
                  <p className="claim-text">{claim.text}</p>
                  <span className="claim-ids">{claim.evidence_ids.join(" · ")}</span>
                </div>
              ))}
            </section>
          )}

          {statements.length > 0 && (
            <section className="section">
              <h2>来源陈述</h2>
              {statements.map((claim) => (
                <div className="claim" key={claim.claim_id}>
                  <span className="claim-type">source statement</span>
                  <p className="claim-text">{claim.text}</p>
                  <span className="claim-ids">{claim.evidence_ids.join(" · ")}</span>
                </div>
              ))}
            </section>
          )}

          {unknownClaims.length > 0 && (
            <section className="section">
              <h2>未知结论</h2>
              {unknownClaims.map((claim) => <p className="claim-text" key={claim.claim_id}>{claim.text}</p>)}
            </section>
          )}

          {response.unknowns.length > 0 && (
            <div className="alert alert-warning">
              <strong>信息缺口</strong>
              <ul className="plain-list">{response.unknowns.map((item) => <li key={item}>{item}</li>)}</ul>
            </div>
          )}
          {response.errors.length > 0 && (
            <div className="alert alert-error">
              <strong>执行错误</strong>
              <ul className="plain-list">{response.errors.map((item) => <li key={item}>{item}</li>)}</ul>
            </div>
          )}

          {response.evidence.length > 0 && (
            <section className="section">
              <div className="section-header"><h2>证据与原始来源</h2><span className="small muted">{response.evidence.length} 条</span></div>
              <div className="news-list">
                {response.evidence.map((item) => (
                  <article className="news-card" key={item.evidence_id}>
                    <div className="news-meta">
                      <span className="chip">{item.kind}</span>
                      <span>{item.source}</span>
                      {item.published_at && <span>{formatDate(item.published_at)}</span>}
                    </div>
                    <h3 className="news-title">{item.title}</h3>
                    <p className="news-excerpt">{item.text}</p>
                    <div className="news-actions">
                      <span className="claim-ids">{item.evidence_id}</span>
                      {item.url && <a href={item.url} target="_blank" rel="noreferrer" className="text-link">核对原文 ↗</a>}
                    </div>
                  </article>
                ))}
              </div>
            </section>
          )}

          <section className="section">
            <h2>工具轨迹</h2>
            {response.tool_trace.map((trace, index) => (
              <div className="tool-row" key={`${trace.tool}-${index}`}>
                <span className="tool-name">{index + 1}. {trace.tool}</span>
                <StatusBadge status={trace.status} />
                <span className="tool-meta">{trace.latency_ms} ms · {trace.result_ids.length} 个返回 ID {trace.error ? `· ${trace.error}` : ""}</span>
              </div>
            ))}
          </section>
          <section className="section">
            <h2>解释边界</h2>
            <ul className="plain-list">{response.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
          </section>
        </section>
      )}
    </>
  );
}
