import type { ResearchBoard } from "./api";
import { formatDate } from "./format.ts";

export const perspectiveLabels = {
  positive: "积极来源表述",
  pressure: "压力来源表述",
  background: "中性背景",
} as const;

const unknownLabels: Record<string, string> = {
  direct_company_materials: "缺少直接企业材料",
  research_relevance: "缺少高相关企业材料",
  content_scope: "正文覆盖有限",
  source_independence: "来源独立性未核查",
  recent_financial_metrics: "缺少近期可比财务数据",
  regulatory_and_judicial_coverage: "缺少监管与司法材料",
  industry_context: "缺少独立行业材料",
  official_policy_materials: "缺少官方政策材料",
  policy_content_coverage: "政策正文覆盖有限",
  media_interpretation_separated: "媒体转述已分离",
  policy_impact_unknown: "政策影响与效果未知",
};

export function unknownLabel(predicate: string): string {
  return unknownLabels[predicate] ?? predicate;
}

export function endOfShanghaiDate(value: string): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) throw new Error("截止日期格式无效");
  const day = new Date(`${value}T00:00:00.000Z`);
  if (Number.isNaN(day.getTime()) || day.toISOString().slice(0, 10) !== value) {
    throw new Error("截止日期不是有效日期");
  }
  return new Date(`${value}T23:59:59.999+08:00`).toISOString();
}

export function shanghaiDateInput(value: string | null | undefined): string {
  if (!value) return "";
  const timestamp = new Date(value).getTime();
  if (!Number.isFinite(timestamp)) return "";
  return new Date(timestamp + 8 * 60 * 60 * 1000).toISOString().slice(0, 10);
}

export function buildResearchMarkdown(board: ResearchBoard): string {
  const evidenceById = new Map(board.evidence.map((item) => [item.evidence_id, item]));
  const lines = [
    `# ${board.company.display_name}（${board.company.stock_code}）证据研究简报`,
    "",
    `- 研究目标：${board.question}`,
    `- 快照：${board.board_id}`,
    `- 生成时间：${formatDate(board.created_at)}`,
    `- 公开时间截止：${board.coverage.published_before ? `${formatDate(board.coverage.published_before)}（含边界，按来源发布时间）` : "未设置"}`,
    `- 状态：${board.status}`,
    `- 材料范围：${board.coverage.direct_material_count} 份入选材料，${board.coverage.excluded_low_relevance_count ?? 0} 份低相关材料被隔离`,
    "",
    "> 本简报整理来源表述与模型分析，不构成企业评级、事实独立证明或投资建议。",
    "",
  ];

  for (const [perspective, title] of Object.entries(perspectiveLabels)) {
    lines.push(`## ${title}`, "");
    const claims = board.claims.filter((claim) => board.perspectives[claim.claim_id] === perspective);
    if (!claims.length) lines.push("当前没有此类材料，未为平衡观点补造内容。", "");
    for (const claim of claims) {
      lines.push(`### ${String(claim.value ?? claim.predicate)}`, "");
      for (const id of claim.evidence_ids) {
        const evidence = evidenceById.get(id);
        if (!evidence) continue;
        lines.push(`- 来源：${evidence.source}${evidence.published_at ? ` · ${formatDate(evidence.published_at)}` : ""}`);
        if (evidence.url) lines.push(`- 原文：${evidence.url}`);
        lines.push(`- 证据：${id}`);
      }
      lines.push(`- 结论：${claim.claim_id}`);
      for (const limitation of claim.limitations) lines.push(`- 边界：${limitation}`);
      lines.push("");
    }
  }

  lines.push("## 信息缺口", "");
  for (const unknown of board.unknowns) {
    lines.push(`### ${unknownLabel(unknown.predicate)}`);
    for (const limitation of unknown.limitations) lines.push(`- ${limitation}`);
    lines.push("");
  }

  lines.push("## 数值与口径对照", "");
  if (!board.comparisons.length) lines.push("当前没有可自动比较的明确数值断言。", "");
  for (const comparison of board.comparisons) {
    lines.push(
      `- ${comparison.left.metric}：${comparison.left.value} ${comparison.left.unit} ↔ ${comparison.right.value} ${comparison.right.unit}；${comparison.kind}。`,
    );
    for (const limitation of comparison.limitations) lines.push(`  - ${limitation}`);
  }

  lines.push("", "## 解释边界", "");
  for (const limitation of board.limitations) lines.push(`- ${limitation}`);
  lines.push("", `Trace: ${board.trace_id}`, "");
  return lines.join("\n");
}
