import type { ResearchEvidence, ResearchRun } from "../lib/api";
import { formatDate } from "../lib/format";
import { unknownLabel } from "../lib/researchBrief";

function EvidenceCard({ item }: { item: ResearchEvidence }) {
  const metadata = item.value as { document_id?: unknown; document_type?: unknown } | null;
  return (
    <article className="claim-evidence-card">
      <strong>{item.title}</strong>
      <div className="claim-source">
        <span>{item.source}</span>
        {item.published_at && <span>{formatDate(item.published_at)}</span>}
        {typeof metadata?.document_id === "string" && <span className="chip">巨潮 {metadata.document_id}</span>}
        {item.url && <a className="text-link" href={item.url} target="_blank" rel="noreferrer">核对原文 ↗</a>}
      </div>
    </article>
  );
}

export function ResearchPlaybookResult({ run }: { run: ResearchRun }) {
  if (run.comparison) {
    const diff = run.comparison;
    return (
      <section className="card playbook-result">
        <span className="eyebrow">两期证据比较</span>
        <h2>研究范围发生了什么变化</h2>
        <p className="small muted">基准 {run.request.period_before ?? "未设置"} → 对比 {run.request.period_after ?? "未设置"}。只比较证据视图，不直接推断企业事实反转。</p>
        <div className="coverage-strip">
          <span><strong>{diff.added_materials.length}</strong> 份新增材料</span>
          <span><strong>{diff.removed_materials.length}</strong> 份退出材料</span>
          <span><strong>{diff.changed_materials.length}</strong> 份版本变化</span>
          <span><strong>{diff.unchanged_material_count}</strong> 份保持不变</span>
        </div>
        {diff.added_materials.length > 0 && <section><h3>新增进入对比期的材料</h3>{diff.added_materials.map((item) => <EvidenceCard item={item} key={item.evidence_id} />)}</section>}
        {diff.removed_materials.length > 0 && <section><h3>不再进入对比期的材料</h3><p className="small muted">退出可能来自时间或筛选范围变化，不表示报道被撤回。</p>{diff.removed_materials.map((item) => <EvidenceCard item={item} key={item.evidence_id} />)}</section>}
        {diff.changed_materials.length > 0 && <p className="alert alert-warning">{diff.changed_materials.length} 份材料存在内容或元数据版本变化，请分别打开两个快照核对。</p>}
        <ul className="plain-list">{diff.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
      </section>
    );
  }

  if (run.policy_result) {
    const result = run.policy_result;
    return (
      <section className="card playbook-result">
        <span className="eyebrow">政策材料追踪</span>
        <h2>{result.topic}</h2>
        <p className="small muted">只整理官方来源的字面命中，不生成政策影响、实施效果或市场判断。</p>
        <div className="coverage-strip">
          <span><strong>{result.coverage.material_count}</strong> 份官方材料</span>
          <span><strong>{result.coverage.metadata_only_count}</strong> 份仅元数据</span>
          <span><strong>{result.coverage.excluded_media_count}</strong> 份媒体转述被分离</span>
        </div>
        {result.evidence.length === 0 && <div className="alert alert-info">当前官方材料库没有命中该主题，未使用媒体或模型生成补位。</div>}
        {result.evidence.map((item) => <EvidenceCard item={item} key={item.evidence_id} />)}
        <section className="research-unknowns">
          <h3>信息缺口</h3>
          <div className="unknown-grid">
            {result.unknowns.map((claim) => (
              <article key={claim.claim_id}>
                <strong>{unknownLabel(claim.predicate)}</strong>
                <ul className="plain-list">{claim.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
              </article>
            ))}
          </div>
        </section>
        <ul className="plain-list">{result.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
      </section>
    );
  }
  return null;
}
