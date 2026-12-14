"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";
import type {
  AtomicClaim,
  CompanyWatchItem,
  EvidenceComparison,
  ResearchBoard,
  ResearchArtifact,
  ResearchCompareResult,
  ResearchEvidence,
  ResearchProject,
  ResearchRun,
} from "../lib/api";
import { formatDate, statusLabel } from "../lib/format";
import {
  buildResearchMarkdown,
  endOfShanghaiDate,
  shanghaiDateInput,
  unknownLabel,
} from "../lib/researchBrief";
import { RecentResearchProjects } from "./RecentResearchProjects";
import { ResearchPlaybookResult } from "./ResearchPlaybookResult";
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

const researchStageLabels = {
  queued: "等待开始",
  collection: "检查并采集公开材料",
  analysis: "分析新闻内容",
  index: "整理新闻检索",
  research: "生成研究简报",
  finished: "研究结束",
};

const playbookLabels = {
  company_event_review: "公司事件复核",
  period_comparison: "两期证据比较",
  policy_tracking: "政策材料追踪",
};

function EvidenceLink({ evidence }: { evidence?: ResearchEvidence }) {
  if (!evidence) return <span className="small muted">证据记录不可用</span>;
  const metadata = evidence.value as {
    document_id?: unknown;
    document_type?: unknown;
    document_url?: unknown;
  } | null;
  return (
    <div className="claim-source">
      <span>{evidence.source}</span>
      {evidence.published_at && <span>{formatDate(evidence.published_at)}</span>}
      {typeof metadata?.document_id === "string" && (
        <span className="chip">巨潮 {metadata.document_id} · {String(metadata.document_type ?? "公告")}</span>
      )}
      {evidence.url && <a href={evidence.url} target="_blank" rel="noreferrer" className="text-link">{typeof metadata?.document_id === "string" ? "公告详情 ↗" : "核对原文 ↗"}</a>}
      {typeof metadata?.document_url === "string" && (
        <a href={metadata.document_url} target="_blank" rel="noreferrer" className="text-link">PDF ↗</a>
      )}
      {!evidence.url && typeof metadata?.document_url !== "string" && <span className="small muted">无原文入口</span>}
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

export function ResearchBoardWorkspace({ companies, initialStockCode, initialBoardId, initialRunId }: {
  companies: CompanyWatchItem[];
  initialStockCode?: string;
  initialBoardId?: string;
  initialRunId?: string;
}) {
  const [stockCode, setStockCode] = useState(
    companies.find((company) => company.stock_code === initialStockCode)?.stock_code
      ?? companies.find((company) => company.stock_code === "300750")?.stock_code
      ?? companies[0]?.stock_code
      ?? "",
  );
  const [companyName, setCompanyName] = useState("");
  const [question, setQuestion] = useState("这家公司近期有哪些积极因素、压力信号和未知问题？");
  const [includeLowRelevance, setIncludeLowRelevance] = useState(false);
  const [asOfDate, setAsOfDate] = useState("");
  const [board, setBoard] = useState<ResearchBoard | null>(null);
  const [currentRun, setCurrentRun] = useState<ResearchRun | null>(null);
  const [artifact, setArtifact] = useState<ResearchArtifact | null>(null);
  const [annotationAuthor, setAnnotationAuthor] = useState("");
  const [annotationText, setAnnotationText] = useState("");
  const [projectConversationIds, setProjectConversationIds] = useState<string[]>([]);
  const [boardId, setBoardId] = useState(initialBoardId ?? "");
  const [leftId, setLeftId] = useState("");
  const [rightId, setRightId] = useState("");
  const [custom, setCustom] = useState<ResearchCompareResult | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const knownCompany = companies.find((company) => company.stock_code === stockCode);
  const runActive = currentRun?.status === "queued" || currentRun?.status === "running";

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
    setArtifact(null);
    setProjectConversationIds([]);
    setBoardId(result.board_id);
    setStockCode(result.company.stock_code);
    setCompanyName(result.company.display_name);
    setQuestion(result.question);
    setIncludeLowRelevance(result.coverage.include_low_relevance ?? false);
    setAsOfDate(shanghaiDateInput(result.coverage.published_before));
    const ids = result.evidence
      .filter((item) => item.kind === "news_article")
      .map((item) => item.evidence_id.replace(/^news:/, "").replace(/:article$/, ""));
    setLeftId(ids[0] ?? "");
    setRightId(ids[1] ?? ids[0] ?? "");
  }

  function acceptRun(result: ResearchRun) {
    setCurrentRun(result);
    setError("");
    if (result.board) applyBoard(result.board);
    if (result.status === "queued" || result.status === "running") return;
    setBusy("");
    if (result.status === "error" || result.status === "interrupted") {
      setError(result.limitations.join("；") || "研究未完成，请重试；已有材料和历史快照仍然保留。");
      return;
    }
    if (result.board) setMessage("研究已完成并保存。你可以继续追问、导出简报或查看与之前的变化。");
  }

  useEffect(() => {
    if (!currentRun || !runActive) return;
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      try {
        const result = await request(`/api/research-runs?run_id=${encodeURIComponent(currentRun.run_id)}`) as ResearchRun;
        if (!cancelled) acceptRun(result);
      } catch {
        if (!cancelled) {
          setError("进度暂时无法读取，系统会继续尝试；研究任务不会在页面上伪装成已完成。");
          setCurrentRun({ ...currentRun });
        }
      }
    }, 1500);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [currentRun, runActive]);

  async function generate(event: FormEvent) {
    event.preventDefault();
    setBusy("board");
    setError("");
    setMessage("");
    setCustom(null);
    setBoard(null);
    setArtifact(null);
    setProjectConversationIds([]);
    setCurrentRun(null);
    try {
      const result = await request("/api/research-runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          stock_code: stockCode,
          company_name: knownCompany ? null : companyName,
          question,
          limit: 20,
          comparison_limit: 10,
          collect_limit: 100,
          include_low_relevance: includeLowRelevance,
          published_before: asOfDate ? endOfShanghaiDate(asOfDate) : null,
        }),
      }) as ResearchRun;
      acceptRun(result);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "研究任务启动失败");
      setCurrentRun(null);
      setBusy("");
    }
  }

  async function replayProject(targetId: string) {
    setBusy("replay");
    setError("");
    setMessage("");
    try {
      const result = await request(`/api/research-projects?run_id=${encodeURIComponent(targetId)}`) as ResearchProject;
      acceptRun(result.project);
      setProjectConversationIds(result.conversation_ids);
      const latestArtifact = result.artifacts[0];
      if (latestArtifact) {
        const savedArtifact = await request(`/api/research-artifacts?artifact_id=${encodeURIComponent(latestArtifact.artifact_id)}`) as ResearchArtifact;
        setArtifact(savedArtifact);
      }
      setMessage("已恢复研究项目、执行进度、Artifact 和已保存简报；后续采集不会改写这次证据。");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "研究项目恢复失败");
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
    setCurrentRun(null);
    setArtifact(null);
    setProjectConversationIds([]);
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
    if (initialRunId) void replayProject(initialRunId);
    else if (initialBoardId) void replay(initialBoardId);
  }, [initialRunId, initialBoardId]);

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

  async function createArtifact() {
    if (!currentRun) return;
    setBusy("artifact");
    setError("");
    try {
      const result = await request("/api/research-projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ run_id: currentRun.run_id }),
      }) as ResearchArtifact;
      setArtifact(result);
      setMessage("Artifact 已保存。它是不可变证据文档，后续批注不会覆盖原始证据。");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Artifact 创建失败");
    } finally {
      setBusy("");
    }
  }

  async function annotate(event: FormEvent) {
    event.preventDefault();
    if (!artifact) return;
    setBusy("annotation");
    setError("");
    try {
      const result = await request("/api/research-artifacts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          artifact_id: artifact.artifact.artifact_id,
          author: annotationAuthor,
          text: annotationText,
        }),
      }) as ResearchArtifact;
      setArtifact(result);
      setAnnotationText("");
      setMessage("批注已独立保存，原始证据 HTML 未发生变化。");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "批注保存失败");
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
      <RecentResearchProjects refreshKey={currentRun?.run_id ?? ""} activeRunId={currentRun?.run_id} />
      <form className="agent-form research-form" onSubmit={generate}>
        <div className="research-question-grid">
          <div>
            <label className="field-label" htmlFor="research-company">企业代码（公司研究必填）</label>
            <input className="input" id="research-company" list="research-company-options" value={stockCode} onChange={(event) => {
              setStockCode(event.target.value.replace(/\D/g, "").slice(0, 6));
              setBoard(null);
              setBoardId("");
              setCurrentRun(null);
              setCustom(null);
            }} pattern="(?:[0-9]{6})?" maxLength={6} inputMode="numeric" placeholder="例如 300750；政策追踪可留空" />
            <datalist id="research-company-options">
              {companies.map((company) => <option value={company.stock_code} key={company.company_id}>{company.display_name}</option>)}
            </datalist>
            {knownCompany ? <p className="small muted">{knownCompany.display_name} · 将自动检查最新公开材料</p> : (
              <>
                <label className="field-label research-cutoff-label" htmlFor="research-company-name">企业名称（可选）</label>
                <input className="input" id="research-company-name" value={companyName} onChange={(event) => setCompanyName(event.target.value)} maxLength={100} placeholder="用于精确匹配相关新闻，例如 宁德时代" />
                <p className="small muted">新企业会自动建立本地研究对象，不需要先学习公司管理功能。</p>
              </>
            )}
            <label className="field-label research-cutoff-label" htmlFor="research-cutoff">公开时间截止日期（可选）</label>
            <input className="input" id="research-cutoff" type="date" value={asOfDate} onChange={(event) => setAsOfDate(event.target.value)} />
            <p className="small muted">按 Asia/Shanghai 时区包含截止日当天；只使用来源发布时间，不冒充当时完整信息环境。</p>
          </div>
          <div>
            <label className="field-label" htmlFor="research-question">研究目标</label>
            <textarea className="textarea" id="research-question" value={question} onChange={(event) => setQuestion(event.target.value)} maxLength={2000} required />
            <p className="small muted">描述你关心的问题。本阶段按企业、时间和材料相关性整理证据，不生成开放式投资判断。</p>
          </div>
        </div>
        <label className="research-scope-toggle">
          <input type="checkbox" checked={includeLowRelevance} onChange={(event) => setIncludeLowRelevance(event.target.checked)} />
          <span><strong>纳入低相关材料复查</strong><small>默认隔离仅正文提及与多股行情汇总；勾选后仍保留来源边界，不视为高相关公司事件。</small></span>
        </label>
        <div className="news-actions">
          <span className="small muted">自动完成采集、分析与证据整理 · 不使用外部 LLM · 不生成买卖评级</span>
          <button className="button button-accent" type="submit" disabled={busy !== "" || (stockCode !== "" && !/^\d{6}$/.test(stockCode)) || !question.trim()}>{runActive ? "正在研究…" : "开始研究"}</button>
        </div>
      </form>
      {currentRun && (
        <section className="card research-run-panel" aria-live="polite">
          <div className="section-header">
            <div>
              <span className="eyebrow">研究进度</span>
              <h2>{researchStageLabels[currentRun.current_stage]}</h2>
            </div>
            <StatusBadge status={currentRun.status} />
          </div>
          {currentRun.playbook && <p className="small muted">{playbookLabels[currentRun.playbook]} · {currentRun.planning_reason ?? "按明确研究范围执行"}</p>}
          {runActive && <p className="small muted">系统正在自动完成后续步骤，无需手动刷新索引。实际耗时取决于新增材料和本地模型。</p>}
          {currentRun.steps.length > 0 && (
            <ol className="research-run-steps">
              {currentRun.steps.map((step) => (
                <li key={step.name} className={`research-run-step research-run-${step.status}`}>
                  <strong>{researchStageLabels[step.name]}</strong>
                  <span>{step.summary}</span>
                </li>
              ))}
            </ol>
          )}
          {!runActive && currentRun.limitations.length > 0 && (
            <div className="alert alert-warning">
              <strong>本次研究边界</strong>
              <ul className="plain-list">{currentRun.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
            </div>
          )}
        </section>
      )}
      {currentRun && <ResearchPlaybookResult run={currentRun} />}
      <section className="card replay-panel">
        <label className="field-label" htmlFor="board-id">研究快照回放</label>
        <div className="form-inline">
          <input className="input" id="board-id" value={boardId} onChange={(event) => setBoardId(event.target.value)} placeholder="board:..." />
          <button className="button button-secondary" type="button" disabled={busy !== "" || !boardId.trim()} onClick={() => void replay()}>{busy === "replay" ? "正在回放…" : "回放历史快照"}</button>
        </div>
        <p className="small muted">回放只读取保存时的证据与结论，不把后续采集包装成实时回答。</p>
      </section>
      {busy && !runActive && <p className="loading">正在执行，不会用模拟材料或外部生成补齐证据。</p>}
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
              {currentRun && <button className="button button-brief-secondary" type="button" disabled={busy !== ""} onClick={() => void createArtifact()}>{busy === "artifact" ? "正在保存…" : "生成 Artifact"}</button>}
              {artifact && <a className="button button-brief-secondary" href={`/api/research-artifacts/export?artifact_id=${encodeURIComponent(artifact.artifact.artifact_id)}`} target="_blank" rel="noreferrer">打开 Artifact</a>}
              <Link className="button button-brief-secondary" href={`/agent?q=${encodeURIComponent(`${board.company.display_name}近期经营怎么样？`)}${currentRun ? `&run_id=${encodeURIComponent(currentRun.run_id)}` : ""}`}>继续追问 AI</Link>
              {projectConversationIds[0] && <Link className="button button-brief-secondary" href={`/agent?conversation=${encodeURIComponent(projectConversationIds[0])}${currentRun ? `&run_id=${encodeURIComponent(currentRun.run_id)}` : ""}`}>恢复项目对话</Link>}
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
      {artifact && (
        <section className="card artifact-panel">
          <div className="section-header">
            <div>
              <span className="eyebrow">可保存、可回放的研究文档</span>
              <h2>{artifact.artifact.title}</h2>
            </div>
            <a className="button button-secondary" href={`/api/research-artifacts/export?artifact_id=${encodeURIComponent(artifact.artifact.artifact_id)}&download=true`}>下载 HTML</a>
          </div>
          <p className="small muted">证据部分不可变；批注独立追加，不覆盖原始材料。导出时不执行脚本或调用外部模型。</p>
          <ul className="plain-list">{artifact.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
          {artifact.annotations.length > 0 && (
            <div>
              <h3>研究批注</h3>
              {artifact.annotations.map((note) => (
                <article className="artifact-note" key={note.annotation_id}>
                  <strong>{note.author}</strong><span className="small muted"> · {formatDate(note.created_at)}</span>
                  <p>{note.text}</p>
                </article>
              ))}
            </div>
          )}
          <form className="artifact-note-form" onSubmit={annotate}>
            <label className="field-label" htmlFor="annotation-author">批注人</label>
            <input className="input" id="annotation-author" value={annotationAuthor} onChange={(event) => setAnnotationAuthor(event.target.value)} maxLength={100} placeholder="你的姓名或标识" required />
            <label className="field-label" htmlFor="annotation-text">添加独立研究批注</label>
            <textarea className="textarea" id="annotation-text" value={annotationText} onChange={(event) => setAnnotationText(event.target.value)} maxLength={3000} placeholder="记录你的复核意见，不修改原始证据" required />
            <button className="button button-secondary" type="submit" disabled={busy !== "" || !annotationAuthor.trim() || !annotationText.trim()}>{busy === "annotation" ? "正在保存…" : "保存批注"}</button>
          </form>
        </section>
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
