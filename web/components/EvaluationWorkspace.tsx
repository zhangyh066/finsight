"use client";

import { useEffect, useState } from "react";
import type {
  EvaluationHumanLabels,
  EvaluationRecord,
  EvaluationReport,
  EvaluationReviewResponse,
  EvaluationSample,
  SimulatedEvaluationReport,
} from "../lib/api";
import { formatConfidence, formatDate } from "../lib/format";
import { StatusBadge } from "./StatusBadge";

const emotionOptions = ["积极", "消极", "中性"] as const;
const categoryOptions = ["公司", "新冠", "经济", "行业", "大盘", "政策", "其它"] as const;
const entityTypeOptions = ["organization", "person", "location", "concept", "other", "none"] as const;
type ReviewStatus = "needs_review" | "reviewed" | "adjudicated";

function metric(value: number | null | undefined): string {
  return value === null || value === undefined ? "未计算" : value.toFixed(4);
}

function ModelOutput({ record, task }: { record: EvaluationRecord; task: "emotion" | "newscat" | "entity" }) {
  const output = record.model_outputs[task];
  if (!output) {
    return (
      <div className="model-output blind-output">
        <span className="eyebrow">分层盲审</span>
        <p className="small muted">模型结果已隐藏。请先独立提交人工标签，保存后再显示模型对照。</p>
      </div>
    );
  }
  return (
    <div className="model-output">
      <span className="eyebrow">模型对照（不是人工标签）</span>
      <div className="model-answer">
        <strong>{output.answer ?? "无答案"}</strong>
        <StatusBadge status={output.decision ?? "missing"} />
      </div>
      <span className="small muted">置信度 {formatConfidence(output.confidence)} · {output.adapter_version ?? "版本未知"}</span>
      <span className="claim-ids">request_id: {output.request_id}</span>
    </div>
  );
}

function ReviewForm({ record, reviewer, setReviewer, onSaved }: {
  record: EvaluationRecord;
  reviewer: string;
  setReviewer: (value: string) => void;
  onSaved: (record: EvaluationRecord) => void;
}) {
  const initialStatus: ReviewStatus = ["needs_review", "reviewed", "adjudicated"].includes(record.review.status)
    ? record.review.status as ReviewStatus
    : "reviewed";
  const [status, setStatus] = useState<ReviewStatus>(initialStatus);
  const [emotion, setEmotion] = useState<EvaluationHumanLabels["emotion"]["label"]>(record.human_labels.emotion.label);
  const [category, setCategory] = useState<EvaluationHumanLabels["newscat"]["label"]>(record.human_labels.newscat.label);
  const [productCategory, setProductCategory] = useState(record.human_labels.newscat.product_category ?? "");
  const [entityText, setEntityText] = useState(record.human_labels.entity.text ?? "");
  const [entityType, setEntityType] = useState<EvaluationHumanLabels["entity"]["entity_type"]>(record.human_labels.entity.entity_type);
  const [notes, setNotes] = useState(record.review.notes ?? "");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  async function submit() {
    setError("");
    setSaved("");
    if (!reviewer.trim()) {
      setError("请填写实际人工评审人标识。");
      return;
    }
    if (status === "needs_review" && notes.trim().length < 5) {
      setError("无法判断时，请填写至少 5 个字符的复核说明。");
      return;
    }
    if (status !== "needs_review" && !emotion && !category && !entityText.trim() && entityType !== "none") {
      setError("请至少填写一个人工标签，或明确选择无实体。");
      return;
    }
    if (entityText.trim() && (!entityType || entityType === "none")) {
      setError("填写主体文本后，必须选择非 none 的主体类型。");
      return;
    }
    if (!entityText.trim() && entityType && entityType !== "none") {
      setError("未填写主体文本时，主体类型只能保留空白或 none。");
      return;
    }
    setLoading(true);
    try {
      const response = await fetch("/api/evaluation/review", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          news_id: record.news_id,
          content_hash: record.content_hash,
          status,
          reviewer: reviewer.trim(),
          review_notes: notes.trim() || null,
          guidelines_version: "finsight-eval-v1",
          human_labels: {
            emotion: { label: emotion, notes: null },
            newscat: { label: category, product_category: productCategory.trim() || null, notes: null },
            entity: { text: entityText.trim() || null, entity_type: entityType, notes: null },
          },
        }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || `提交失败（${response.status}）`);
      const result = payload as EvaluationReviewResponse;
      onSaved(result.record);
      setSaved(`人工评审已保存，当前历史版本 ${result.history_count} 个。`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "提交失败，请稍后重试。");
    } finally {
      setLoading(false);
    }
  }

  return (
    <form className="review-form" onChange={() => { setError(""); setSaved(""); }} onSubmit={(event) => { event.preventDefault(); void submit(); }}>
      <div className="review-source">
        <div className="news-meta">
          <span className="chip">{record.feed_id}</span>
          <span>{record.content_scope}</span>
          <span>{formatDate(record.published_at)}</span>
          <StatusBadge status={record.review.status} />
        </div>
        <h2>{record.title}</h2>
        <p className="news-excerpt">{record.text}</p>
        <div className="news-actions">
          <span className="claim-ids">{record.news_id} · 历史 {record.history_count} 个版本</span>
          <a className="text-link" href={record.original_url} target="_blank" rel="noreferrer">核对原始来源 ↗</a>
        </div>
        <span className="claim-ids">content_hash: {record.content_hash}</span>
      </div>

      {record.review.status === "adjudicated" && (
        <div className="alert alert-warning">当前记录已终审，只能以新的“终审”修订覆盖；普通复核会被后端拒绝。</div>
      )}
      <div className="review-controls">
        <label>
          <span className="field-label">实际人工评审人</span>
          <input className="input" value={reviewer} onChange={(event) => setReviewer(event.target.value)} maxLength={100} placeholder="姓名或工号，不能填写模型/Agent" required />
        </label>
        <label>
          <span className="field-label">评审状态</span>
          <select className="select" value={status} onChange={(event) => setStatus(event.target.value as ReviewStatus)}>
            <option value="reviewed">已复核</option>
            <option value="needs_review">无法判断，待复核</option>
            <option value="adjudicated">终审</option>
          </select>
        </label>
      </div>

      <section className="review-task">
        <ModelOutput record={record} task="emotion" />
        <label>
          <span className="field-label">人工情绪标签</span>
          <select className="select" value={emotion ?? ""} onChange={(event) => setEmotion(event.target.value as EvaluationHumanLabels["emotion"]["label"])}>
            <option value="">未标注</option>
            {emotionOptions.map((option) => <option key={option} value={option}>{option}</option>)}
          </select>
        </label>
      </section>

      <section className="review-task">
        <ModelOutput record={record} task="newscat" />
        <div className="review-label-grid">
          <label>
            <span className="field-label">人工领域标签（原七类）</span>
            <select className="select" value={category ?? ""} onChange={(event) => setCategory(event.target.value as EvaluationHumanLabels["newscat"]["label"])}>
              <option value="">未标注</option>
              {categoryOptions.map((option) => <option key={option} value={option}>{option}</option>)}
            </select>
          </label>
          <label>
            <span className="field-label">产品分类映射（可选，不参与模型指标）</span>
            <input className="input" value={productCategory} onChange={(event) => setProductCategory(event.target.value)} maxLength={100} placeholder="例如：宏观经济" />
          </label>
        </div>
      </section>

      <section className="review-task">
        <ModelOutput record={record} task="entity" />
        <div className="review-label-grid">
          <label>
            <span className="field-label">人工主体原文</span>
            <input className="input" value={entityText} onChange={(event) => setEntityText(event.target.value)} maxLength={300} placeholder="只填写摘要中明确出现的主体；无主体可留空" />
          </label>
          <label>
            <span className="field-label">主体类型</span>
            <select className="select" value={entityType ?? ""} onChange={(event) => setEntityType(event.target.value as EvaluationHumanLabels["entity"]["entity_type"])}>
              <option value="">未标注</option>
              {entityTypeOptions.map((option) => <option key={option} value={option}>{option === "none" ? "none · 无明确主体" : option}</option>)}
            </select>
          </label>
        </div>
      </section>

      <label>
        <span className="field-label">复核说明</span>
        <textarea className="textarea review-notes" value={notes} onChange={(event) => setNotes(event.target.value)} maxLength={3000} placeholder="记录判断依据；无法判断时至少填写 5 个字符" />
      </label>
      {error && <div className="alert alert-error" role="alert">{error}</div>}
      {saved && <div className="alert alert-info" role="status">{saved}</div>}
      <div className="news-actions">
        <span className="small muted">保存只写入人工评审库，不修改新闻或模型输出。</span>
        <button className="button button-accent" type="submit" disabled={loading}>{loading ? "正在保存…" : "保存人工评审"}</button>
      </div>
    </form>
  );
}

export function EvaluationWorkspace({ initialItems, initialMetrics, initialSimulated }: {
  initialItems: EvaluationRecord[];
  initialMetrics: EvaluationReport;
  initialSimulated: SimulatedEvaluationReport;
}) {
  const [items, setItems] = useState(initialItems);
  const [selectedId, setSelectedId] = useState(initialItems[0]?.news_id ?? "");
  const [reviewer, setReviewer] = useState("");
  const [metrics, setMetrics] = useState(initialMetrics);
  const [simulated, setSimulated] = useState(initialSimulated);
  const [simulatedBusy, setSimulatedBusy] = useState(false);
  const [simulatedError, setSimulatedError] = useState("");
  const [metricsError, setMetricsError] = useState("");
  const [sample, setSample] = useState<EvaluationSample | null>(null);
  const [sampleBusy, setSampleBusy] = useState(false);
  const [sampleError, setSampleError] = useState("");
  const selected = items.find((item) => item.news_id === selectedId) ?? items[0];

  function applySample(result: EvaluationSample) {
    setSample(result);
    setItems(result.items);
    setSelectedId(result.items[0]?.news_id ?? "");
  }

  async function loadSample(sampleId: string) {
    setSampleError("");
    try {
      const response = await fetch(`/api/evaluation/samples?sample_id=${encodeURIComponent(sampleId)}`, { cache: "no-store" });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "盲审样本读取失败");
      applySample(payload as EvaluationSample);
    } catch (error) {
      setSampleError(error instanceof Error ? error.message : "盲审样本读取失败");
    }
  }

  useEffect(() => {
    const sampleId = window.localStorage.getItem("finsight.evaluation.sample_id");
    if (sampleId) void loadSample(sampleId);
  }, []);

  async function createSample() {
    setSampleBusy(true);
    setSampleError("");
    try {
      const response = await fetch("/api/evaluation/samples", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target_count: 30, seed: "finsight-minimum-truth-v1" }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "盲审样本创建失败");
      const result = payload as EvaluationSample;
      window.localStorage.setItem("finsight.evaluation.sample_id", result.sample_id);
      applySample(result);
    } catch (error) {
      setSampleError(error instanceof Error ? error.message : "盲审样本创建失败");
    } finally {
      setSampleBusy(false);
    }
  }

  function exitSample() {
    window.localStorage.removeItem("finsight.evaluation.sample_id");
    setSample(null);
    setItems(initialItems);
    setSelectedId(initialItems[0]?.news_id ?? "");
    setSampleError("");
  }

  async function refreshMetrics() {
    try {
      const response = await fetch("/api/evaluation/metrics", { cache: "no-store" });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "指标刷新失败");
      setMetrics(payload as EvaluationReport);
      setMetricsError("");
    } catch (error) {
      setMetricsError(error instanceof Error ? `评审已保存，但${error.message}` : "评审已保存，但指标刷新失败");
    }
  }

  function saved(record: EvaluationRecord) {
    setItems((current) => current.map((item) => item.news_id === record.news_id ? record : item));
    void refreshMetrics();
    if (sample) void loadSample(sample.sample_id);
  }

  async function runSimulated() {
    setSimulatedBusy(true);
    setSimulatedError("");
    try {
      const response = await fetch("/api/evaluation/simulated", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ limit: 20, strategy: "stratified" }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "模拟评审失败");
      setSimulated(payload as SimulatedEvaluationReport);
    } catch (error) {
      setSimulatedError(error instanceof Error ? error.message : "模拟评审失败");
    } finally {
      setSimulatedBusy(false);
    }
  }

  return (
    <>
      <section className="metrics-panel">
        <div className="section-header">
          <div><span className="eyebrow">当前评审范围</span><h2>当前人工评估指标</h2></div>
          <StatusBadge status={metrics.evaluation_status} />
        </div>
        <div className="three-column">
          <div className="metric-card"><span>情绪 Macro-F1</span><strong>{metric(metrics.emotion.macro_f1)}</strong><small>{metrics.emotion.evaluated_count} 条有效标签</small></div>
          <div className="metric-card"><span>领域 Macro-F1</span><strong>{metric(metrics.newscat.macro_f1)}</strong><small>{metrics.newscat.evaluated_count} 条有效标签</small></div>
          <div className="metric-card"><span>主体严格匹配</span><strong>{metric(metrics.entity.strict_match_accuracy)}</strong><small>{metrics.entity.evaluated_count} 条有效标签</small></div>
        </div>
        {metricsError && <div className="alert alert-error">{metricsError}</div>}
      </section>
      <section className="metrics-panel simulated-panel">
        <div className="section-header">
          <div><span className="eyebrow">独立模拟评审 · 不是人工真值</span><h2>模拟规则与 FinCUGE 分歧</h2></div>
          <button className="button button-secondary" type="button" disabled={simulatedBusy} onClick={() => void runSimulated()}>{simulatedBusy ? "正在模拟…" : "运行 20 条分层模拟评审"}</button>
        </div>
        <div className="three-column">
          <div className="metric-card"><span>模拟评审记录</span><strong>{simulated.record_count}</strong><small>{simulated.generator}</small></div>
          <div className="metric-card"><span>任务分歧</span><strong>{simulated.disagreement_count}</strong><small>不是模型错误率</small></div>
          <div className="metric-card"><span>人工指标受影响</span><strong>{simulated.human_metrics_affected ? "是" : "否"}</strong><small>两套结果分账保存</small></div>
        </div>
        {simulatedError && <div className="alert alert-error">{simulatedError}</div>}
        <ul className="plain-list">{simulated.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
        {simulated.disagreements.length > 0 && (
          <details>
            <summary>查看前 {Math.min(10, simulated.disagreements.length)} 条待复核分歧</summary>
            {simulated.disagreements.slice(0, 10).map((item, index) => (
              <p className="small" key={`${item.news_id}:${item.task}:${index}`}><span className="code">{item.news_id}</span> · {item.task}：FinCUGE={item.model_answer ?? "空"} / 模拟={item.simulated_answer ?? "空"}</p>
            ))}
          </details>
        )}
      </section>
      <section className="metrics-panel blind-sample-panel">
        <div className="section-header">
          <div>
            <span className="eyebrow">最小人工真值 · 固定分层盲审</span>
            <h2>{sample ? `已复核 ${sample.reviewed_count}/${sample.items.length} 条` : "先独立判断，再查看模型答案"}</h2>
          </div>
          <div className="news-actions">
            {sample && <StatusBadge status={sample.status} />}
            <button className="button button-secondary" type="button" disabled={sampleBusy} onClick={() => void createSample()}>{sampleBusy ? "正在准备…" : sample ? "恢复当前 30 条盲审" : "开始 30 条分层盲审"}</button>
            {sample && <button className="button" type="button" onClick={exitSample}>退出盲审</button>}
          </div>
        </div>
        <p className="small muted">按来源与文本长度固定抽样，不根据模型答案挑选样本。实际人员提交前隐藏模型输出；模拟评审不会进入人工指标。</p>
        {sampleError && <div className="alert alert-error">{sampleError}</div>}
        {sample && <ul className="plain-list">{sample.limitations.map((item) => <li key={item}>{item}</li>)}</ul>}
      </section>
      <div className="evaluation-layout">
        <aside className="evaluation-queue" aria-label="待评审新闻队列">
          <div className="section-header"><h2>评审队列</h2><span className="small muted">{items.length} 条</span></div>
          <div className="evaluation-list">
            {items.map((item, index) => (
              <button type="button" key={item.news_id} className={`evaluation-item${item.news_id === selected?.news_id ? " selected" : ""}`} onClick={() => setSelectedId(item.news_id)} aria-pressed={item.news_id === selected?.news_id}>
                <span className="evaluation-item-meta"><span>{index + 1}. {item.feed_id}</span><StatusBadge status={item.review.status} /></span>
                <strong>{item.title}</strong>
                <span className="small muted">{formatDate(item.published_at)}</span>
              </button>
            ))}
          </div>
        </aside>
        {selected && <ReviewForm key={selected.news_id} record={selected} reviewer={reviewer} setReviewer={setReviewer} onSaved={saved} />}
      </div>
      <details className="evaluation-guidelines">
        <summary>查看标注口径与解释边界</summary>
        <ul className="plain-list">
          <li>只根据当前标题和 feed 摘要判断，不利用外部事实补写标签。</li>
          <li>情绪只描述文本倾向，不表示投资价值、经营改善或股票走势。</li>
          <li>领域保留公司、新冠、经济、行业、大盘、政策、其它七类，产品映射单独记录。</li>
          <li>主体必须是摘要中明确出现的原文；无明确主体选择 none，无法确定选择待复核。</li>
          <li>未标注、待复核和过期评审不进入指标；小样本不能外推到市场总体。</li>
        </ul>
      </details>
    </>
  );
}
