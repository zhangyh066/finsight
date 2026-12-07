"use client";

import Link from "next/link";
import { useState } from "react";
import type { EventCandidate, EventReviewResponse } from "../lib/api";
import { formatDate } from "../lib/format";
import { StatusBadge } from "./StatusBadge";

function CandidateSources({ candidate }: { candidate: EventCandidate }) {
  return (
    <div className="candidate-sources">
      {(["left", "right"] as const).map((side) => {
        const isLeft = side === "left";
        return (
          <section className="candidate-source" key={side}>
            <div className="news-meta"><span>{isLeft ? "左侧材料" : "右侧材料"}</span><span>{isLeft ? candidate.left_feed_id : candidate.right_feed_id}</span></div>
            <h3>{isLeft ? candidate.left_title : candidate.right_title}</h3>
            <p className="small muted">发布时间：{formatDate(isLeft ? candidate.left_published_at : candidate.right_published_at)}</p>
            <div className="news-actions">
              <Link className="text-link" href={`/news/${encodeURIComponent(isLeft ? candidate.left_news_id : candidate.right_news_id)}`}>查看平台材料</Link>
              <a className="text-link" href={isLeft ? candidate.left_url : candidate.right_url} target="_blank" rel="noreferrer">核对原始来源 ↗</a>
            </div>
          </section>
        );
      })}
    </div>
  );
}

function ReviewForm({ candidate, reviewer, setReviewer, onSaved }: {
  candidate: EventCandidate;
  reviewer: string;
  setReviewer: (value: string) => void;
  onSaved: (candidate: EventCandidate, response: EventReviewResponse) => void;
}) {
  const [action, setAction] = useState<"confirm" | "reject">("confirm");
  const [title, setTitle] = useState("");
  const [eventType, setEventType] = useState("unknown");
  const [notes, setNotes] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState<EventReviewResponse | null>(null);

  async function submit() {
    setError("");
    setSaved(null);
    if (!reviewer.trim()) return setError("请填写实际人工评审人。");
    if (action === "confirm" && title.trim().length < 3) return setError("首次确认事件需要至少 3 个字符的标题。");
    if (notes.trim().length < 10) return setError("请填写至少 10 个字符的原文核查依据。");
    setLoading(true);
    try {
      const response = await fetch("/api/events/review", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          candidate_id: candidate.candidate_id,
          action,
          event_title: action === "confirm" ? title.trim() : null,
          event_type: eventType.trim() || "unknown",
          reviewer: reviewer.trim(),
          verification_notes: notes.trim(),
        }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || `复核提交失败（${response.status}）`);
      const result = payload as EventReviewResponse;
      onSaved({
        ...candidate,
        status: result.status,
        event_id: result.event_id,
        reviewer: reviewer.trim(),
        verification_notes: notes.trim(),
      }, result);
      setSaved(result);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "提交失败，请稍后重试。");
    } finally {
      setLoading(false);
    }
  }

  if (saved) {
    return (
      <div className="alert alert-info" role="status">
        <strong>{saved.status === "confirmed" ? "候选已确认并形成事件关联" : "候选已拒绝，未创建事件"}</strong>
        <p>复核记录已保存。确认只表示人工关联判断，不证明其中事实已独立验证。</p>
        {saved.event_id && <Link className="text-link" href={`/events/${encodeURIComponent(saved.event_id)}`}>打开事件时间线 →</Link>}
      </div>
    );
  }

  return (
    <form className="event-review-form" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
      <div className="review-controls">
        <label>
          <span className="field-label">实际人工评审人</span>
          <input className="input" value={reviewer} onChange={(event) => setReviewer(event.target.value)} maxLength={100} placeholder="姓名或工号，不能填写模型/Agent" required />
        </label>
        <label>
          <span className="field-label">复核动作</span>
          <select className="select" value={action} onChange={(event) => setAction(event.target.value as "confirm" | "reject")}>
            <option value="confirm">确认属于同一事件</option>
            <option value="reject">拒绝此事件关联</option>
          </select>
        </label>
      </div>
      {action === "confirm" && (
        <div className="review-controls">
          <label>
            <span className="field-label">事件标题</span>
            <input className="input" value={title} onChange={(event) => setTitle(event.target.value)} maxLength={200} placeholder="概括具体事件，而不是宽泛主题" required />
          </label>
          <label>
            <span className="field-label">事件类型</span>
            <input className="input" value={eventType} onChange={(event) => setEventType(event.target.value)} maxLength={100} placeholder="例如：policy / company_event" />
          </label>
        </div>
      )}
      <label>
        <span className="field-label">原文核查依据</span>
        <textarea className="textarea review-notes" value={notes} onChange={(event) => setNotes(event.target.value)} minLength={10} maxLength={3000} placeholder="说明主体、时间、事件事实及数值是否一致；至少 10 个字符" required />
      </label>
      {error && <div className="alert alert-error" role="alert">{error}</div>}
      <div className="news-actions">
        <span className="small muted">确认或拒绝只记录人工关联判断，不证明事实已独立验证。</span>
        <button className="button button-accent" type="submit" disabled={loading}>{loading ? "正在保存…" : action === "confirm" ? "确认并保存事件" : "保存拒绝决定"}</button>
      </div>
    </form>
  );
}

export function EventReviewWorkspace({ initialCandidates }: { initialCandidates: EventCandidate[] }) {
  const [candidates, setCandidates] = useState(initialCandidates);
  const [selectedId, setSelectedId] = useState(initialCandidates[0]?.candidate_id ?? "");
  const [reviewer, setReviewer] = useState("");
  const selected = candidates.find((candidate) => candidate.candidate_id === selectedId) ?? candidates[0];

  if (!selected) return null;
  const reviewed = ["confirmed", "rejected"].includes(selected.status);

  return (
    <div className="evaluation-layout event-review-layout">
      <aside className="evaluation-queue" aria-label="事件候选队列">
        <div className="section-header"><h2>候选队列</h2><span className="small muted">{candidates.length} 条</span></div>
        <div className="evaluation-list">
          {candidates.map((candidate, index) => (
            <button type="button" key={candidate.candidate_id} className={`evaluation-item${candidate.candidate_id === selected.candidate_id ? " selected" : ""}`} onClick={() => setSelectedId(candidate.candidate_id)} aria-pressed={candidate.candidate_id === selected.candidate_id}>
              <span className="evaluation-item-meta"><span>{index + 1}. {candidate.semantic_score.toFixed(3)}</span><StatusBadge status={candidate.status} /></span>
              <strong>{candidate.left_title}</strong>
              <strong>{candidate.right_title}</strong>
            </button>
          ))}
        </div>
      </aside>
      <section className="review-form">
        <div className="section-header">
          <div><span className="eyebrow">原文复核</span><h2>候选原文核对</h2></div>
          <StatusBadge status={selected.status} />
        </div>
        <div className="news-meta">
          <span>语义分 {selected.semantic_score.toFixed(3)}（不是概率）</span>
          <span>标题相似 {selected.title_similarity.toFixed(3)}</span>
          <span>间隔 {selected.time_distance_days.toFixed(1)} 天</span>
          <span>{selected.match_version}</span>
        </div>
        <CandidateSources candidate={selected} />
        <div className="chip-list">
          {selected.conflict_reasons.map((reason) => <span className="chip" key={reason}>{reason}</span>)}
        </div>
        <details className="candidate-evidence">
          <summary>查看检测依据与共享词</summary>
          <p className="small muted">共享词：{selected.shared_terms.join("、") || "无"}</p>
          <ul className="plain-list">{selected.evidence.map((item) => <li key={item}>{item}</li>)}</ul>
        </details>
        <p className="claim-ids">{selected.candidate_id}</p>
        {reviewed ? (
          <div className="alert alert-info">
            <strong>{selected.status === "confirmed" ? "该候选已确认" : "该候选已拒绝"}</strong>
            <p>评审人：{selected.reviewer ?? "未知"} · 时间：{formatDate(selected.reviewed_at)}</p>
            <p>{selected.verification_notes ?? "未保留核查说明"}</p>
            {selected.event_id && <Link className="text-link" href={`/events/${encodeURIComponent(selected.event_id)}`}>查看关联事件 →</Link>}
          </div>
        ) : (
          <ReviewForm key={selected.candidate_id} candidate={selected} reviewer={reviewer} setReviewer={setReviewer} onSaved={(updated) => {
            setCandidates((current) => current.map((item) => item.candidate_id === updated.candidate_id ? updated : item));
          }} />
        )}
      </section>
    </div>
  );
}
