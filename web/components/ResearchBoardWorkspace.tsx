"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";
import type {
  AtomicClaim,
  CompanyWatchItem,
  ResearchBoard,
  ResearchArtifact,
  ResearchEvidence,
  ResearchProject,
  ResearchRun,
} from "../lib/api";
import { formatDate } from "../lib/format";
import {
  buildResearchMarkdown,
  endOfShanghaiDate,
  shanghaiDateInput,
  unknownLabel,
  readableExcerpt,
} from "../lib/researchBrief";
import { RecentResearchProjects } from "./RecentResearchProjects";
import { ResearchPlaybookResult } from "./ResearchPlaybookResult";
import { ResearchSnapshotCompare } from "./ResearchSnapshotCompare";
import { StatusBadge } from "./StatusBadge";

const perspectiveMeta = {
  positive: { title: "积极新闻", detail: "FinCUGE 标题情绪" },
  pressure: { title: "消极新闻", detail: "FinCUGE 标题情绪" },
  background: { title: "中性与待判断", detail: "中性标题或暂未返回分类" },
};

const researchStageLabels = {
  queued: "等待开始",
  collection: "检查并采集公开材料",
  analysis: "分析新闻标题情绪",
  index: "整理新闻检索",
  research: "生成研究简报",
  finished: "研究结束",
};

const playbookLabels = {
  company_event_review: "公司近期新闻",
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

function ClaimSection({ title, detail, claims, evidence }: {
  title: string;
  detail: string;
  claims: AtomicClaim[];
  evidence: ResearchEvidence[];
}) {
  const byId = new Map(evidence.map((item) => [item.evidence_id, item]));
  return (
    <section className="research-column">
      <div className="research-column-heading">
        <h2>{title}</h2>
        <p>{detail}</p>
        <span>{claims.length} 条</span>
      </div>
      {claims.length === 0 && <p className="small muted">暂无此类新闻。</p>}
      {claims.map((claim) => {
        const article = claim.evidence_ids.map((id) => byId.get(id)).find((item) => item?.kind === "news_article");
        const excerpt = readableExcerpt((article?.text ?? "").split("\n").slice(1).join("\n"));
        return (
          <details className="claim-evidence-card" key={claim.claim_id}>
            <summary>{article?.title ?? String(claim.value ?? claim.predicate)}</summary>
            <div className="claim-evidence-body">
              <div className="news-meta">
                <span className="chip">FinCUGE · 标题情绪</span>
              </div>
              {excerpt && <p>{excerpt.length > 320 ? `${excerpt.slice(0, 320)}…` : excerpt}</p>}
              <EvidenceLink evidence={article} />
            </div>
          </details>
        );
      })}
    </section>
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
  const [question, setQuestion] = useState("这家公司近期有哪些重要新闻？");
  const [includeLowRelevance, setIncludeLowRelevance] = useState(true);
  const [asOfDate, setAsOfDate] = useState("");
  const [board, setBoard] = useState<ResearchBoard | null>(null);
  const [currentRun, setCurrentRun] = useState<ResearchRun | null>(null);
  const [artifact, setArtifact] = useState<ResearchArtifact | null>(null);
  const [annotationAuthor, setAnnotationAuthor] = useState("");
  const [annotationText, setAnnotationText] = useState("");
  const [projectConversationIds, setProjectConversationIds] = useState<string[]>([]);
  const [boardId, setBoardId] = useState(initialBoardId ?? "");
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
          setError("进度暂时无法读取，正在自动重试。已有研究任务会继续执行。");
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
          limit: 100,
          comparison_limit: 0,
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
      setMessage("已恢复研究项目、执行进度和已保存简报。");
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
      setMessage("已打开保存时的新闻清单和研究结果。");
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
    setMessage("已导出包含新闻摘要、原始链接和标题情绪的 Markdown 简报。");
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
      setMessage("研究文档已保存，可以继续添加笔记。");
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
            <label className="field-label research-cutoff-label" htmlFor="research-cutoff">截止日期（可选）</label>
            <input className="input" id="research-cutoff" type="date" value={asOfDate} onChange={(event) => setAsOfDate(event.target.value)} />
            <p className="small muted">留空表示近期已采集新闻；选择日期则包含当天。</p>
          </div>
          <div>
            <label className="field-label" htmlFor="research-question">研究目标</label>
            <textarea className="textarea" id="research-question" value={question} onChange={(event) => setQuestion(event.target.value)} maxLength={2000} required />
            <p className="small muted">例如“近期有哪些重要新闻”或“近期分红与资本运作动态”。</p>
          </div>
        </div>
        <label className="research-scope-toggle">
          <input type="checkbox" checked={includeLowRelevance} onChange={(event) => setIncludeLowRelevance(event.target.checked)} />
          <span><strong>包含行业动态与公司相关提及</strong><small>默认展示近期采集的全部相关线索，便于发现重要变化。</small></span>
        </label>
        <div className="news-actions">
          <span className="small muted">近期最多 100 条 · 标题情绪 · 来源与发布时间</span>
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
          {currentRun.playbook && <p className="small muted">{playbookLabels[currentRun.playbook]}</p>}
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
            <details className="turn-details">
              <summary>部分步骤未完成</summary>
              <ul className="plain-list">{currentRun.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
            </details>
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
        <p className="small muted">重新打开已保存的研究结果和当时的新闻清单。</p>
      </section>
      {busy && !runActive && <p className="loading">正在整理研究结果…</p>}
      {error && <div className="alert alert-error">{error}</div>}
      {message && <div className="alert alert-info">{message}</div>}
      {board && (
        <div className="research-result">
          <section className="research-brief-hero">
            <div className="brief-topline">
              <span className="brief-kicker">COMPANY NEWS · {board.company.company_id}</span>
              <StatusBadge status={board.status} />
            </div>
            <h2>{board.company.display_name}<span>研究简报</span></h2>
            <p className="brief-question">{board.question}</p>
            <p className="brief-thesis">
              {board.claims.length
                ? `共整理 ${board.coverage.direct_material_count} 条近期新闻：积极 ${groups.positive.length} 条、消极 ${groups.pressure.length} 条、中性与待判断 ${groups.background.length} 条。FinCUGE 根据新闻标题完成情绪分类。`
                : "暂未找到相关新闻，请调整企业名称或时间范围后重试。"}
            </p>
            <div className="brief-actions">
              <button className="button button-brief" type="button" onClick={exportBrief}>导出 Markdown</button>
              <button className="button button-brief-secondary" type="button" onClick={() => void copySnapshotLink()}>复制快照链接</button>
              {currentRun && <button className="button button-brief-secondary" type="button" disabled={busy !== ""} onClick={() => void createArtifact()}>{busy === "artifact" ? "正在保存…" : "保存研究文档"}</button>}
              {artifact && <a className="button button-brief-secondary" href={`/api/research-artifacts/export?artifact_id=${encodeURIComponent(artifact.artifact.artifact_id)}`} target="_blank" rel="noreferrer">打开研究文档</a>}
              <Link className="button button-brief-secondary" href={`/agent?q=${encodeURIComponent(`${board.company.display_name}近期有哪些重要新闻？`)}${currentRun ? `&run_id=${encodeURIComponent(currentRun.run_id)}` : ""}`}>继续追问 AI</Link>
              {projectConversationIds[0] && <Link className="button button-brief-secondary" href={`/agent?conversation=${encodeURIComponent(projectConversationIds[0])}${currentRun ? `&run_id=${encodeURIComponent(currentRun.run_id)}` : ""}`}>恢复项目对话</Link>}
            </div>
          </section>
          <div className="coverage-strip">
            <span><strong>{board.coverage.direct_material_count}</strong> 条不同标题</span>
            {board.coverage.published_before && <span><strong>{shanghaiDateInput(board.coverage.published_before)}</strong> 截止</span>}
            {(board.coverage.duplicate_title_count ?? 0) > 0 && <span><strong>{board.coverage.duplicate_title_count}</strong> 条同标题已去重</span>}
            {(board.coverage.excluded_low_relevance_count ?? 0) > 0 && <span><strong>{board.coverage.excluded_low_relevance_count}</strong> 条相关提及已筛选</span>}
            <span><strong>{Object.keys(board.coverage.publisher_counts).length}</strong> 个发布者</span>
            {board.coverage.earliest_published_at && <span>覆盖 {formatDate(board.coverage.earliest_published_at)} 至 {formatDate(board.coverage.latest_published_at)}</span>}
            <span>生成于 {formatDate(board.created_at)}</span>
          </div>
          <div className="brief-reading-guide">
            <strong>按标题情绪分组</strong>
            <span>点击新闻标题可阅读摘要、查看发布者、时间与原文链接。</span>
          </div>
          <div className="research-grid">
            {(Object.keys(perspectiveMeta) as Array<keyof typeof perspectiveMeta>).map((key) => (
              <ClaimSection key={key} title={perspectiveMeta[key].title} detail={perspectiveMeta[key].detail} claims={groups[key]} evidence={board.evidence} />
            ))}
          </div>
          {board.unknowns.length > 0 && (
            <section className="section research-unknowns">
              <h2>待补充材料</h2>
              <div className="unknown-grid">
                {board.unknowns.map((claim) => (
                  <article key={claim.claim_id}>
                    <strong>{unknownLabel(claim.predicate)}</strong>
                    <ul className="plain-list">{claim.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
                  </article>
                ))}
              </div>
            </section>
          )}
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
            <textarea className="textarea" id="annotation-text" value={annotationText} onChange={(event) => setAnnotationText(event.target.value)} maxLength={3000} placeholder="记录你的想法或后续研究方向" required />
            <button className="button button-secondary" type="submit" disabled={busy !== "" || !annotationAuthor.trim() || !annotationText.trim()}>{busy === "annotation" ? "正在保存…" : "保存批注"}</button>
          </form>
        </section>
      )}
      <ResearchSnapshotCompare stockCode={stockCode} currentBoardId={board?.board_id ?? ""} />

    </>
  );
}
