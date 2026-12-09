"use client";

import { useEffect, useState } from "react";
import type {
  AtomicClaim,
  ResearchBoardSummary,
  ResearchEvidence,
  ResearchSnapshotDiff,
} from "../lib/api";
import { formatDate } from "../lib/format";
import { shanghaiDateInput, unknownLabel } from "../lib/researchBrief";

function snapshotLabel(board: ResearchBoardSummary): string {
  const cutoff = board.published_before
    ? `截至 ${shanghaiDateInput(board.published_before)}`
    : "未设截止日期";
  return `${formatDate(board.created_at)} · ${board.material_count} 份 · ${cutoff} · ${board.board_id.slice(-6)}`;
}

function EvidenceLine({ evidence }: { evidence: ResearchEvidence }) {
  return (
    <div className="snapshot-evidence-line">
      <strong>{evidence.title}</strong>
      <div className="claim-source">
        <span>{evidence.source}</span>
        {evidence.published_at && <span>{formatDate(evidence.published_at)}</span>}
        {evidence.url && <a className="text-link" href={evidence.url} target="_blank" rel="noreferrer">核对原文 ↗</a>}
      </div>
    </div>
  );
}

function ClaimList({ title, claims }: { title: string; claims: AtomicClaim[] }) {
  if (!claims.length) return null;
  return (
    <details className="snapshot-claim-list">
      <summary>{title}（{claims.length}）</summary>
      <ul className="plain-list">
        {claims.map((claim) => <li key={claim.claim_id}>{String(claim.value ?? claim.predicate)}</li>)}
      </ul>
    </details>
  );
}

export function ResearchSnapshotCompare({ stockCode, currentBoardId }: {
  stockCode: string;
  currentBoardId: string;
}) {
  const [boards, setBoards] = useState<ResearchBoardSummary[]>([]);
  const [beforeId, setBeforeId] = useState("");
  const [afterId, setAfterId] = useState("");
  const [diff, setDiff] = useState<ResearchSnapshotDiff | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError("");
      setDiff(null);
      try {
        const response = await fetch(`/api/research-boards?stock_code=${encodeURIComponent(stockCode)}`);
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || `快照列表读取失败（${response.status}）`);
        if (cancelled) return;
        const items = payload as ResearchBoardSummary[];
        setBoards(items);
        const after = items.find((item) => item.board_id === currentBoardId) ?? items[0];
        const before = after
          ? items.find((item) => item.board_id !== after.board_id && item.created_at < after.created_at)
          : undefined;
        setAfterId(after?.board_id ?? "");
        setBeforeId(before?.board_id ?? "");
      } catch (caught) {
        if (!cancelled) {
          setBoards([]);
          setError(caught instanceof Error ? caught.message : "快照列表读取失败");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => { cancelled = true; };
  }, [stockCode, currentBoardId]);

  async function compare() {
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/research-boards", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ before_board_id: beforeId, after_board_id: afterId }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || `快照比较失败（${response.status}）`);
      setDiff(payload as ResearchSnapshotDiff);
    } catch (caught) {
      setDiff(null);
      setError(caught instanceof Error ? caught.message : "快照比较失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="card custom-compare snapshot-compare">
      <summary>比较两个研究快照</summary>
      <p className="small muted">只比较材料、来源陈述和未知事项的变化，不自动判断企业事实被证明或推翻。</p>
      {boards.length < 2 && !loading && (
        <p className="small muted">同一企业至少需要两份快照。调整公开时间截止日期或材料范围后，再生成一份研究简报即可比较。</p>
      )}
      {boards.length >= 2 && (
        <div className="custom-compare-form">
          <div>
            <label className="field-label" htmlFor="snapshot-before">基准快照（之前）</label>
            <select className="select" id="snapshot-before" value={beforeId} onChange={(event) => setBeforeId(event.target.value)}>
              <option value="">选择基准快照</option>
              {boards.map((item) => <option value={item.board_id} key={`before:${item.board_id}`}>{snapshotLabel(item)}</option>)}
            </select>
          </div>
          <div>
            <label className="field-label" htmlFor="snapshot-after">对比快照（之后）</label>
            <select className="select" id="snapshot-after" value={afterId} onChange={(event) => setAfterId(event.target.value)}>
              <option value="">选择对比快照</option>
              {boards.map((item) => <option value={item.board_id} key={`after:${item.board_id}`}>{snapshotLabel(item)}</option>)}
            </select>
          </div>
          <button className="button" type="button" disabled={busy || !beforeId || !afterId || beforeId === afterId} onClick={() => void compare()}>
            {busy ? "正在比较…" : "查看证据差异"}
          </button>
        </div>
      )}
      {loading && <p className="loading">正在读取已保存快照…</p>}
      {error && <div className="alert alert-error">{error}</div>}
      {diff && (
        <div className="snapshot-diff-result">
          <div className="coverage-strip">
            <span><strong>{diff.added_materials.length}</strong> 份新增材料</span>
            <span><strong>{diff.removed_materials.length}</strong> 份退出材料</span>
            <span><strong>{diff.changed_materials.length}</strong> 份版本变化</span>
            <span><strong>{diff.unchanged_material_count}</strong> 份保持不变</span>
          </div>
          {!diff.changes_detected && <p className="alert alert-info">两份快照的证据视图完全一致，没有检测到材料、来源陈述或未知事项变化。</p>}
          {diff.added_materials.length > 0 && (
            <section className="snapshot-diff-section"><h3>新增进入对比快照的材料</h3>{diff.added_materials.map((item) => <EvidenceLine evidence={item} key={item.evidence_id} />)}</section>
          )}
          {diff.removed_materials.length > 0 && (
            <section className="snapshot-diff-section"><h3>不再进入对比快照的材料</h3><p className="small muted">退出可能来自时间、相关性或数量上限变化，不表示原报道被撤回。</p>{diff.removed_materials.map((item) => <EvidenceLine evidence={item} key={item.evidence_id} />)}</section>
          )}
          {diff.changed_materials.length > 0 && (
            <section className="snapshot-diff-section">
              <h3>同一材料的内容或元数据版本变化</h3>
              {diff.changed_materials.map((revision) => (
                <article className="comparison-card" key={revision.evidence_id}>
                  <div className="comparison-values">
                    <div><span className="chip">基准版本</span><EvidenceLine evidence={revision.before} /></div>
                    <div><span className="chip">对比版本</span><EvidenceLine evidence={revision.after} /></div>
                  </div>
                </article>
              ))}
            </section>
          )}
          <ClaimList title="新增来源陈述" claims={diff.added_claims} />
          <ClaimList title="不再出现的来源陈述" claims={diff.removed_claims} />
          {(diff.new_unknowns.length > 0 || diff.absent_unknowns.length > 0) && (
            <section className="snapshot-diff-section">
              <h3>未知事项变化</h3>
              {diff.new_unknowns.length > 0 && <p><strong>新增缺口：</strong>{diff.new_unknowns.map((item) => unknownLabel(item.predicate)).join("、")}</p>}
              {diff.absent_unknowns.length > 0 && <p><strong>不再出现：</strong>{diff.absent_unknowns.map((item) => unknownLabel(item.predicate)).join("、")}。这不等于缺口已解决。</p>}
            </section>
          )}
          <ul className="plain-list">{diff.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
        </div>
      )}
    </details>
  );
}
