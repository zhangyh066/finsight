"use client";

import { FormEvent, useMemo, useState } from "react";
import type {
  AtomicClaim,
  CompanyWatchItem,
  EvidenceComparison,
  ResearchBoard,
  ResearchCompareResult,
  ResearchEvidence,
} from "../lib/api";
import { formatDate } from "../lib/format";
import { StatusBadge } from "./StatusBadge";

const perspectiveMeta = {
  positive: { title: "积极来源表述", detail: "来源中的积极文本，不等于经营改善。" },
  pressure: { title: "压力来源表述", detail: "来源中的压力或风险文本，不等于风险已成立。" },
  background: { title: "中性背景", detail: "中性、缺失或需要保留的原始材料。" },
};

const comparisonLabels = {
  same: "数值一致",
  rounded_match: "舍入后一致",
  period_mismatch: "期间不同",
  subject_mismatch: "主体不同",
  unit_mismatch: "单位或量纲不同",
  revision: "修订线索",
  numeric_conflict: "数值冲突",
  incomparable: "不可比",
};

function EvidenceLink({ evidence }: { evidence?: ResearchEvidence }) {
  if (!evidence) return <span className="small muted">证据记录不可用</span>;
  return (
    <div className="claim-source">
      <span>{evidence.source}</span>
      {evidence.published_at && <span>{formatDate(evidence.published_at)}</span>}
      {evidence.url && <a href={evidence.url} target="_blank" rel="noreferrer" className="text-link">核对原文 ↗</a>}
    </div>
  );
}

function ClaimSection({ title, detail, claims, evidence, decisions }: {
  title: string;
  detail: string;
  claims: AtomicClaim[];
  evidence: ResearchEvidence[];
  decisions: ResearchBoard["decisions"];
}) {
  const byId = new Map(evidence.map((item) => [item.evidence_id, item]));
  return (
    <section className="research-column">
      <div className="research-column-heading">
        <h2>{title}</h2>
        <p>{detail}</p>
        <span>{claims.length} 条</span>
      </div>
      {claims.length === 0 && <p className="small muted">当前没有此类材料，系统不会为平衡观点而补造。</p>}
      {claims.map((claim) => {
        const article = claim.evidence_ids.map((id) => byId.get(id)).find((item) => item?.kind === "news_article");
        return (
          <details className="claim-evidence-card" key={claim.claim_id}>
            <summary>{String(claim.value ?? claim.predicate)}</summary>
            <div className="claim-evidence-body">
              <div className="news-meta">
                <span className="chip">{claim.claim_type}</span>
                <span className="chip">{claim.support_status}</span>
                {decisions[claim.claim_id] && <span className="chip">FinCUGE {decisions[claim.claim_id]}</span>}
              </div>
              <EvidenceLink evidence={article} />
              <p className="small muted">claim <span className="code">{claim.claim_id}</span></p>
              <p className="small muted">原文位置 {claim.quote_start}–{claim.quote_end}</p>
              <ul className="plain-list">{claim.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
            </div>
          </details>
        );
      })}
    </section>
  );
}

function ComparisonCards({ comparisons, evidence }: {
  comparisons: EvidenceComparison[];
  evidence: ResearchEvidence[];
}) {
  const byId = new Map(evidence.map((item) => [item.evidence_id, item]));
  if (!comparisons.length) return <p className="small muted">当前没有可自动比较的明确数值断言。</p>;
  return (
    <div className="comparison-list">
      {comparisons.map((comparison) => {
        const left = byId.get(comparison.left.evidence_id);
        const right = byId.get(comparison.right.evidence_id);
        return (
          <article className={`comparison-card comparison-${comparison.kind}`} key={comparison.comparison_id}>
            <div className="section-header">
              <span className="chip">{comparisonLabels[comparison.kind]}</span>
              <span className="small muted">{comparison.left.metric} · {comparison.left.period ?? "期间未知"}</span>
            </div>
            <div className="comparison-values">
              {[comparison.left, comparison.right].map((assertion, index) => {
                const source = index === 0 ? left : right;
                return (
                  <div className="comparison-value" key={`${comparison.comparison_id}:${index}`}>
                    <span className="small muted">{index === 0 ? "左侧材料" : "右侧材料"}</span>
                    <strong>{assertion.value} {assertion.unit}</strong>
                    <span className="small muted">规范化：{index === 0 ? comparison.left_normalized : comparison.right_normalized}</span>
                    <EvidenceLink evidence={source} />
                  </div>
                );
              })}
            </div>
            <ul className="plain-list">{comparison.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
          </article>
        );
      })}
    </div>
  );
}

export function ResearchBoardWorkspace({ companies }: { companies: CompanyWatchItem[] }) {
  const [stockCode, setStockCode] = useState(companies.find((company) => company.stock_code === "300750")?.stock_code ?? companies[0]?.stock_code ?? "300750");
  const [question, setQuestion] = useState("这家公司近期有哪些积极因素、压力信号和未知问题？");
  const [board, setBoard] = useState<ResearchBoard | null>(null);
  const [boardId, setBoardId] = useState("");
  const [leftId, setLeftId] = useState("");
  const [rightId, setRightId] = useState("");
  const [custom, setCustom] = useState<ResearchCompareResult | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const groups = useMemo(() => ({
    positive: board?.claims.filter((claim) => board.perspectives[claim.claim_id] === "positive") ?? [],
    pressure: board?.claims.filter((claim) => board.perspectives[claim.claim_id] === "pressure") ?? [],
    background: board?.claims.filter((claim) => board.perspectives[claim.claim_id] === "background") ?? [],
  }), [board]);

  async function request(path: string, init?: RequestInit) {
    const response = await fetch(path, init);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `请求失败（${response.status}）`);
    return payload;
  }

  async function generate(event: FormEvent) {
    event.preventDefault();
    setBusy("board");
    setError("");
    setCustom(null);
    try {
      const result = await request("/api/research-board", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ stock_code: stockCode, question, limit: 20, comparison_limit: 10 }),
      }) as ResearchBoard;
      setBoard(result);
      setBoardId(result.board_id);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "研究板生成失败");
      setBoard(null);
    } finally {
      setBusy("");
    }
  }

  async function replay() {
    if (!boardId.trim()) return;
    setBusy("replay");
    setError("");
    try {
      const result = await request(`/api/research-board?board_id=${encodeURIComponent(boardId.trim())}`) as ResearchBoard;
      setBoard(result);
      setStockCode(result.company.stock_code);
      setQuestion(result.question);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "快照回放失败");
    } finally {
      setBusy("");
    }
  }

  async function compare() {
    setBusy("compare");
    setError("");
    try {
      const result = await request("/api/research-compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ left_news_id: leftId, right_news_id: rightId }),
      }) as ResearchCompareResult;
      setCustom(result);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "材料对照失败");
      setCustom(null);
    } finally {
      setBusy("");
    }
  }

  const customEvidence = custom ? [
    { evidence_id: `news:${custom.left.news_id}:article`, kind: "news_article", title: custom.left.title, source: custom.left.publisher, source_locator: custom.left.original_url, url: custom.left.original_url, published_at: custom.left.published_at, text: custom.left.content, value: null, limitations: [] },
    { evidence_id: `news:${custom.right.news_id}:article`, kind: "news_article", title: custom.right.title, source: custom.right.publisher, source_locator: custom.right.original_url, url: custom.right.original_url, published_at: custom.right.published_at, text: custom.right.content, value: null, limitations: [] },
  ] satisfies ResearchEvidence[] : [];

  return (
    <>
      <form className="agent-form research-form" onSubmit={generate}>
        <div className="research-question-grid">
          <div>
            <label className="field-label" htmlFor="research-company">研究企业</label>
            <select className="select" id="research-company" value={stockCode} onChange={(event) => setStockCode(event.target.value)}>
              {companies.map((company) => <option value={company.stock_code} key={company.company_id}>{company.display_name} · {company.stock_code}</option>)}
            </select>
          </div>
          <div>
            <label className="field-label" htmlFor="research-question">研究问题</label>
            <textarea className="textarea" id="research-question" value={question} onChange={(event) => setQuestion(event.target.value)} maxLength={2000} required />
          </div>
        </div>
        <div className="news-actions">
          <span className="small muted">内部证据工作流 · 不使用外部 LLM · 不生成综合买卖评级</span>
          <button className="button button-accent" type="submit" disabled={busy !== "" || !question.trim()}>{busy === "board" ? "正在整理证据…" : "生成证据研究板"}</button>
        </div>
      </form>
      <section className="card replay-panel">
        <label className="field-label" htmlFor="board-id">研究快照回放</label>
        <div className="form-inline">
          <input className="input" id="board-id" value={boardId} onChange={(event) => setBoardId(event.target.value)} placeholder="board:..." />
          <button className="button button-secondary" type="button" disabled={busy !== "" || !boardId.trim()} onClick={() => void replay()}>{busy === "replay" ? "正在回放…" : "回放历史快照"}</button>
        </div>
        <p className="small muted">回放只读取保存时的证据与结论，不把后续采集包装成实时回答。</p>
      </section>
      {busy && <p className="loading">正在执行，不会用模拟材料或外部生成补齐证据。</p>}
      {error && <div className="alert alert-error">{error}</div>}
      {board && (
        <div className="research-result">
          <section className="research-summary">
            <div>
              <span className="eyebrow">{board.company.company_id}</span>
              <h2>{board.company.display_name} · 证据研究板</h2>
              <p>{board.question}</p>
            </div>
            <StatusBadge status={board.status} />
          </section>
          <div className="coverage-strip">
            <span><strong>{board.coverage.direct_material_count}</strong> 份直接材料</span>
            <span><strong>{board.coverage.upstream_only_count}</strong> 份未直接命中线索</span>
            <span><strong>{board.coverage.comparison_count}</strong> 组数值对照</span>
            <span>快照 {formatDate(board.created_at)}</span>
          </div>
          <div className="research-grid">
            {(Object.keys(perspectiveMeta) as Array<keyof typeof perspectiveMeta>).map((key) => (
              <ClaimSection key={key} title={perspectiveMeta[key].title} detail={perspectiveMeta[key].detail} claims={groups[key]} evidence={board.evidence} decisions={board.decisions} />
            ))}
          </div>
          <section className="section research-unknowns">
            <h2>信息缺口</h2>
            <div className="unknown-grid">
              {board.unknowns.map((claim) => (
                <article key={claim.claim_id}>
                  <strong>{claim.predicate}</strong>
                  <ul className="plain-list">{claim.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
                </article>
              ))}
            </div>
          </section>
          <section className="section">
            <div className="section-header"><div><h2>数值与口径对照</h2><p>只在上下文可比时判断冲突，不按来源数量投票。</p></div></div>
            <ComparisonCards comparisons={board.comparisons} evidence={board.evidence} />
          </section>
          <section className="section">
            <h2>解释边界</h2>
            <ul className="plain-list">{board.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
            <p className="small muted">board <span className="code">{board.board_id}</span> · trace <span className="code">{board.trace_id}</span></p>
          </section>
        </div>
      )}
      <details className="card custom-compare">
        <summary>自定义双原文对照</summary>
        <div className="custom-compare-form">
          <input className="input" value={leftId} onChange={(event) => setLeftId(event.target.value)} placeholder="左侧 news:..." aria-label="左侧新闻 ID" />
          <input className="input" value={rightId} onChange={(event) => setRightId(event.target.value)} placeholder="右侧 news:..." aria-label="右侧新闻 ID" />
          <button className="button" type="button" disabled={busy !== "" || !leftId || !rightId} onClick={() => void compare()}>{busy === "compare" ? "正在对照…" : "比较两条材料"}</button>
        </div>
        {custom && <ComparisonCards comparisons={custom.comparisons} evidence={customEvidence} />}
      </details>
    </>
  );
}
