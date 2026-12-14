"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import type { AgentEvidence, AgentResponse } from "../lib/api";
import { formatDate } from "../lib/format";
import { StatusBadge } from "./StatusBadge";

const samples = [
  "最近一周人工智能产业有哪些重要变化？",
  "国家统计局1—10月份工业企业利润有哪些相关事件？",
  "宁德时代近期经营怎么样？",
];

function evidenceQuestion(item: AgentEvidence) {
  if (item.kind === "news_article") return `查询新闻 ${item.evidence_id.replace(/:article$/, "")}`;
  return `查询事件 ${item.evidence_id.replace(/:archive$/, "")} 的时间线`;
}

function AgentAnswer({ response, onAsk }: {
  response: AgentResponse;
  onAsk: (question: string) => Promise<void>;
}) {
  const facts = response.claims.filter((claim) => claim.claim_type === "fact");
  const statements = response.claims.filter((claim) => claim.claim_type === "source_statement");
  const unknownClaims = response.claims.filter((claim) => claim.claim_type === "unknown");
  const news = response.evidence.filter((item) => item.kind === "news_article");
  const rewritten = response.resolved_question && response.resolved_question !== response.question;

  return (
    <section className="answer-box conversation-answer">
      <div className="section-header">
        <div>
          <span className="eyebrow">证据回答</span>
          <h2>研究回答</h2>
        </div>
        <StatusBadge status={response.status} />
      </div>
      {rewritten && (
        <div className="resolved-query">
          <span>本轮实际检索</span>
          <strong>{response.resolved_question}</strong>
          <small>
            {response.query_rewrite?.method === "qwen3_base" ? "Qwen3 原始底座改写 · 本地校验" : "结构化规则继承"}
            {response.query_rewrite?.inherit_time ? " · 继承上一轮时间" : ""}
          </small>
        </div>
      )}
      <p>{response.direct_answer}</p>
      <p className="small muted">轮次 <span className="code">{response.session_id}</span> · {formatDate(response.created_at)}</p>
      <div className="alert alert-info">
        查询范围：{response.coverage.scope} · 结果 {response.coverage.result_count} 条证据 ·
        词法命中 {response.coverage.lexical_hit_count ?? "不适用"} ·
        最高语义分 {response.coverage.max_semantic_score?.toFixed(3) ?? "不适用"}
      </div>
      {response.coverage.index_current === false && (
        <div className="alert alert-warning">
          本次使用历史索引快照{response.coverage.index_created_at ? `（构建于 ${formatDate(response.coverage.index_created_at)}）` : ""}，不包含尚未重建的最新采集或正文变化。
        </div>
      )}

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
          <div className="section-header">
            <h2>证据与原始来源</h2>
            <div className="evidence-follow-actions">
              {news.length >= 2 && (
                <button className="sample-button" type="button" onClick={() => void onAsk(`对比 ${news[0].evidence_id.replace(/:article$/, "")} 和 ${news[1].evidence_id.replace(/:article$/, "")}`)}>
                  对比本轮前两篇
                </button>
              )}
              <span className="small muted">{response.evidence.length} 条</span>
            </div>
          </div>
          <div className="news-list">
            {response.evidence.map((item, index) => (
              <article className="news-card" key={item.evidence_id}>
                <div className="news-meta">
                  <span className="chip">{item.kind}</span>
                  <span>材料 {index + 1}</span>
                  <span>{item.source}</span>
                  {item.published_at && <span>{formatDate(item.published_at)}</span>}
                </div>
                <h3 className="news-title">{item.title}</h3>
                <p className="news-excerpt">{item.text}</p>
                <div className="news-actions">
                  <span className="claim-ids">{item.evidence_id}</span>
                  <div className="evidence-follow-actions">
                    <button className="sample-button" type="button" onClick={() => void onAsk(evidenceQuestion(item))}>查询此材料</button>
                    {item.url && <a href={item.url} target="_blank" rel="noreferrer" className="text-link">核对原文 ↗</a>}
                  </div>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}

      <details className="turn-details">
        <summary>工具轨迹与解释边界</summary>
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
      </details>
    </section>
  );
}

export function AgentWorkspace({ initialQuestion, initialConversationId, initialRunId }: {
  initialQuestion?: string;
  initialConversationId?: string;
  initialRunId?: string;
}) {
  const [question, setQuestion] = useState(initialQuestion?.trim() || samples[1]);
  const [turns, setTurns] = useState<AgentResponse[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(initialConversationId ?? null);
  const [researchRunId, setResearchRunId] = useState<string | null>(initialRunId ?? null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(Boolean(initialConversationId));

  useEffect(() => {
    if (initialRunId) setResearchRunId(initialRunId);
  }, [initialRunId]);

  useEffect(() => {
    if (!initialConversationId) return;
    void fetch(`/api/agent/conversations/${initialConversationId}`, { cache: "no-store" })
      .then(async (result) => {
        const payload = await result.json();
        if (!result.ok) throw new Error(payload.error || `读取失败（${result.status}）`);
        const history = payload as AgentResponse[];
        setTurns(history);
        const linkedRunId = history.at(-1)?.research_run_id;
        if (linkedRunId) setResearchRunId(linkedRunId);
      })
      .catch((caught) => setError(caught instanceof Error ? caught.message : "对话历史读取失败"))
      .finally(() => setHistoryLoading(false));
  }, [initialConversationId]);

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
        body: JSON.stringify({ question: value, top_k: 3, conversation_id: conversationId, research_run_id: researchRunId }),
      });
      const payload = await result.json();
      if (!result.ok) throw new Error(payload.error || `请求失败（${result.status}）`);
      const response = payload as AgentResponse;
      setTurns((current) => [...current, response]);
      setConversationId(response.conversation_id);
      if (response.research_run_id) setResearchRunId(response.research_run_id);
      if (response.conversation_id) {
        const project = response.research_run_id ? `&run_id=${encodeURIComponent(response.research_run_id)}` : "";
        window.history.replaceState(null, "", `/agent?conversation=${response.conversation_id}${project}`);
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "请求失败，请稍后重试。");
    } finally {
      setLoading(false);
    }
  }

  function newConversation() {
    setTurns([]);
    setConversationId(null);
    setResearchRunId(null);
    setQuestion("");
    setError("");
    window.history.replaceState(null, "", "/agent");
  }

  const latestContext = turns.at(-1)?.conversation_context;

  return (
    <>
      <div className="conversation-toolbar">
        <div>
          <strong>连续研究对话</strong>
          <span>{latestContext?.active_company_name ? `当前主体：${latestContext.active_company_name}` : "尚未锁定研究主体"}</span>
        </div>
        <div className="news-actions">
          {researchRunId && <Link className="button button-secondary" href={`/research?run_id=${encodeURIComponent(researchRunId)}`}>返回研究项目</Link>}
          <button className="button button-secondary" type="button" onClick={newConversation} disabled={loading}>新建对话</button>
        </div>
      </div>
      <form className="agent-form" onSubmit={(event) => { event.preventDefault(); void ask(question); }}>
        <label className="field-label" htmlFor="agent-question">研究问题或追问</label>
        <textarea
          id="agent-question"
          className="textarea"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="例如先问“宁德时代近期经营怎么样？”，再追问“那它的风险呢？”"
          maxLength={2000}
        />
        <div className="news-actions">
          <span className="small muted">本地规则 + Qwen3 原始底座改写 · 证据工具与模板回答 · 不使用外部 LLM</span>
          <button className="button button-accent" type="submit" disabled={loading || historyLoading}>
            {loading ? "正在检索证据…" : turns.length ? "继续追问" : "获取有来源的回答"}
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
      {historyLoading && <p className="loading">正在恢复这段对话的结构化上下文与历史轮次…</p>}
      {loading && <p className="loading">正在解析追问并调用证据工具，不会把历史回答当作新事实。</p>}
      {error && <div className="alert alert-error">{error}</div>}
      {!historyLoading && turns.length === 0 && (
        <div className="conversation-empty">
          <strong>从一次有来源的查询开始</strong>
          <p>后续可以追问“那它的风险呢？”或“对比刚才前两篇”。上下文只继承研究对象、时间与证据 ID，不继承未经验证的答案。</p>
        </div>
      )}
      <div className="conversation-list">
        {turns.map((response) => (
          <article className="conversation-turn" key={response.session_id} id={`turn-${response.session_id}`}>
            <div className="user-message">
              <span>你的问题</span>
              <p>{response.question}</p>
            </div>
            <AgentAnswer response={response} onAsk={ask} />
          </article>
        ))}
      </div>
    </>
  );
}
