"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";
import type {
  AtomicClaim,
  CompanyWatchItem,
  EvidenceComparison,
  ResearchBoard,
  ResearchCompareResult,
  ResearchEvidence,
} from "../lib/api";
import { formatDate, statusLabel } from "../lib/format";
import {
  buildResearchMarkdown,
  endOfShanghaiDate,
  shanghaiDateInput,
  unknownLabel,
} from "../lib/researchBrief";
import { EmptyState } from "./EmptyState";
import { ResearchSnapshotCompare } from "./ResearchSnapshotCompare";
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
                <span className="chip">来源陈述</span>
                <span className="chip">原文片段已校验</span>
                {decisions[claim.claim_id] && <span className="chip">FinCUGE · {statusLabel(decisions[claim.claim_id] ?? "")}</span>}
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

export function ResearchBoardWorkspace({ companies, initialStockCode, initialBoardId }: {
  companies: CompanyWatchItem[];
  initialStockCode?: string;
  initialBoardId?: string;
}) {
  const [stockCode, setStockCode] = useState(
    companies.find((company) => company.stock_code === initialStockCode)?.stock_code
      ?? companies.find((company) => company.stock_code === "300750")?.stock_code
      ?? companies[0]?.stock_code
      ?? "300750",
  );
  const [question, setQuestion] = useState("这家公司近期有哪些积极因素、压力信号和未知问题？");
  const [includeLowRelevance, setIncludeLowRelevance] = useState(false);
  const [asOfDate, setAsOfDate] = useState("");
  const [board, setBoard] = useState<ResearchBoard | null>(null);
  const [boardId, setBoardId] = useState(initialBoardId ?? "");
  const [leftId, setLeftId] = useState("");
  const [rightId, setRightId] = useState("");
  const [custom, setCustom] = useState<ResearchCompareResult | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const groups = useMemo(() => ({
    positive: board?.claims.filter((claim) => board.perspectives[claim.claim_id] === "positive") ?? [],
    pressure: board?.claims.filter((claim) => board.perspectives[claim.claim_id] === "pressure") ?? [],
    background: board?.claims.filter((claim) => board.perspectives[claim.claim_id] === "background") ?? [],
  }), [board]);
  const comparisonMaterials = useMemo(() => board?.evidence
    .filter((item) => item.kind === "news_article")
    .map((item) => ({
      id: item.evidence_id.replace(/^news:/, "").replace(/:article$/, ""),
      title: item.title,
    })) ?? [], [board]);

  async function request(path: string, init?: RequestInit) {
    const response = await fetch(path, init);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `请求失败（${response.status}）`);
    return payload;
  }

  function applyBoard(result: ResearchBoard) {
    setBoard(result);
    setBoardId(result.board_id);
    setStockCode(result.company.stock_code);
    setQuestion(result.question);
    setIncludeLowRelevance(result.coverage.include_low_relevance ?? false);
    setAsOfDate(shanghaiDateInput(result.coverage.published_before));
    const ids = result.evidence
      .filter((item) => item.kind === "news_article")
      .map((item) => item.evidence_id.replace(/^news:/, "").replace(/:article$/, ""));
    setLeftId(ids[0] ?? "");
    setRightId(ids[1] ?? ids[0] ?? "");
  }

  async function generate(event: FormEvent) {
    event.preventDefault();
    setBusy("board");
    setError("");
    setMessage("");
    setCustom(null);
    try {
      const result = await request("/api/research-board", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          stock_code: stockCode,
          question,
          limit: 20,
          comparison_limit: 10,
          include_low_relevance: includeLowRelevance,
          published_before: asOfDate ? endOfShanghaiDate(asOfDate) : null,
        }),
      }) as ResearchBoard;
      applyBoard(result);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "研究板生成失败");
      setBoard(null);
    } finally {
      setBusy("");
    }
  }

  async function replay(targetId?: string) {
    const target = (targetId ?? boardId).trim();
    if (!target) return;
    setBusy("replay");
    setError("");
    setMessage("");
    try {
      const result = await request(`/api/research-board?board_id=${encodeURIComponent(target)}`) as ResearchBoard;
      applyBoard(result);
      setMessage("已回放不可变研究快照；后续采集不会改写本次结果。");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "快照回放失败");
    } finally {
      setBusy("");
    }
  }

  useEffect(() => {
    if (initialBoardId) void replay(initialBoardId);
  }, [initialBoardId]);

  function exportBrief() {
    if (!board) return;
    const blob = new Blob([buildResearchMarkdown(board)], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `FinSight-${board.company.stock_code}-${board.board_id.slice(-8)}.md`;
    anchor.click();
    URL.revokeObjectURL(url);
    setMessage("已导出包含原始链接、证据 ID、信息缺口和解释边界的 Markdown 简报。");
  }

  async function copySnapshotLink() {
    if (!board) return;
    const url = `${window.location.origin}/research?board_id=${encodeURIComponent(board.board_id)}`;
    try {
      await navigator.clipboard.writeText(url);
      setMessage("快照链接已复制。接收方需要能够访问同一个 FinSight 服务与数据库。");
    } catch {
      setError(`无法访问剪贴板，请手动复制：${url}`);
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

  if (!companies.length) {
    return (
      <EmptyState
        title="先添加一家关注企业"
        detail="研究板只使用真实采集并与企业直接关联的材料。添加企业并完成采集与模型处理后，再回来生成研究简报。"
      >
        <Link href="/companies" className="button button-accent">添加企业并采集新闻</Link>
      </EmptyState>
    );
  }

  return (
    <>
      <form className="agent-form research-form" onSubmit={generate}>
        <div className="research-question-grid">
          <div>
            <label className="field-label" htmlFor="research-company">研究企业</label>
            <select className="select" id="research-company" value={stockCode} onChange={(event) => {
              setStockCode(event.target.value);
              setBoard(null);
              setBoardId("");
              setCustom(null);
            }}>
              {companies.map((company) => <option value={company.stock_code} key={company.company_id}>{company.display_name} · {company.stock_code}</option>)}
            </select>
            <label className="field-label research-cutoff-label" htmlFor="research-cutoff">公开时间截止日期（可选）</label>
            <input className="input" id="research-cutoff" type="date" value={asOfDate} onChange={(event) => setAsOfDate(event.target.value)} />
            <p className="small muted">按 Asia/Shanghai 时区包含截止日当天；只使用来源发布时间，不冒充当时完整信息环境。</p>
          </div>
          <div>
            <label className="field-label" htmlFor="research-question">研究目标</label>
            <textarea className="textarea" id="research-question" value={question} onChange={(event) => setQuestion(event.target.value)} maxLength={2000} required />
            <p className="small muted">研究目标会记录到快照和导出简报；证据筛选使用下方明确规则，不把自由文本伪装成开放推理。</p>
          </div>
        </div>
        <label className="research-scope-toggle">
          <input type="checkbox" checked={includeLowRelevance} onChange={(event) => setIncludeLowRelevance(event.target.checked)} />
          <span><strong>纳入低相关材料复查</strong><small>默认隔离仅正文提及与多股行情汇总；勾选后仍保留来源边界，不视为高相关公司事件。</small></span>
        </label>
        <div className="news-actions">
          <span className="small muted">内部证据工作流 · 不使用外部 LLM · 不生成综合买卖评级</span>
          <button className="button button-accent" type="submit" disabled={busy !== "" || !question.trim()}>{busy === "board" ? "正在整理证据…" : "生成研究简报"}</button>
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
      {message && <div className="alert alert-info">{message}</div>}
      {board && (
        <div className="research-result">
          <section className="research-brief-hero">
            <div className="brief-topline">
              <span className="brief-kicker">EVIDENCE BRIEF · {board.company.company_id}</span>
              <StatusBadge status={board.status} />
            </div>
            <h2>{board.company.display_name}<span>研究简报</span></h2>
            <p className="brief-question">{board.question}</p>
            <p className="brief-thesis">
              {board.claims.length
                ? `从 ${board.coverage.direct_material_count} 份入选材料中整理出 ${groups.positive.length} 条积极、${groups.pressure.length} 条压力与 ${groups.background.length} 条背景表述。以下是来源观点的证据地图，不是企业经营评级。`
                : "当前没有足够的高相关材料形成研究结论。系统保留信息缺口，没有生成替代内容。"}
            </p>
            <div className="brief-actions">
              <button className="button button-brief" type="button" onClick={exportBrief}>导出 Markdown</button>
              <button className="button button-brief-secondary" type="button" onClick={() => void copySnapshotLink()}>复制快照链接</button>
              <Link className="button button-brief-secondary" href={`/agent?q=${encodeURIComponent(`${board.company.display_name}近期经营怎么样？`)}`}>继续追问 AI</Link>
            </div>
          </section>
          <div className="coverage-strip">
            <span><strong>{board.coverage.direct_material_count}</strong> 份入选材料</span>
            {board.coverage.published_before && <span><strong>{shanghaiDateInput(board.coverage.published_before)}</strong> 公开时间截止 · {board.coverage.excluded_by_time_filter_count ?? 0} 份被时间过滤</span>}
            <span><strong>{board.coverage.excluded_low_relevance_count ?? 0}</strong> 份低相关隔离</span>
            <span><strong>{Object.keys(board.coverage.publisher_counts).length}</strong> 个发布者</span>
            <span><strong>{board.coverage.comparison_count}</strong> 组数值对照</span>
            <span>快照 {formatDate(board.created_at)}</span>
          </div>
          <div className="brief-reading-guide">
            <strong>怎样阅读这份简报</strong>
            <span>先看三类来源表述，再核对信息缺口；展开任一结论可查看原文与模型判定。来源数量不等于独立验证次数。</span>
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
                  <strong>{unknownLabel(claim.predicate)}</strong>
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
      <ResearchSnapshotCompare stockCode={stockCode} currentBoardId={board?.board_id ?? ""} />
      <details className="card custom-compare">
        <summary>对照本简报中的两份材料</summary>
        <p className="small muted">直接选择材料，不再需要手动复制新闻 ID。对照只描述文本与数值口径，不判断来源真假。</p>
        <div className="custom-compare-form">
          <select className="select" value={leftId} onChange={(event) => setLeftId(event.target.value)} aria-label="左侧材料">
            <option value="">选择左侧材料</option>
            {comparisonMaterials.map((item) => <option value={item.id} key={`left:${item.id}`}>{item.title}</option>)}
          </select>
          <select className="select" value={rightId} onChange={(event) => setRightId(event.target.value)} aria-label="右侧材料">
            <option value="">选择右侧材料</option>
            {comparisonMaterials.map((item) => <option value={item.id} key={`right:${item.id}`}>{item.title}</option>)}
          </select>
          <button className="button" type="button" disabled={busy !== "" || !leftId || !rightId || leftId === rightId} onClick={() => void compare()}>{busy === "compare" ? "正在对照…" : "比较两条材料"}</button>
        </div>
        {custom && <ComparisonCards comparisons={custom.comparisons} evidence={customEvidence} />}
      </details>
    </>
  );
}
