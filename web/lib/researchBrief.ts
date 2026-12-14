import type { ResearchBoard } from "./api";
import { formatDate } from "./format.ts";

export const perspectiveLabels = {
  positive: "积极新闻",
  pressure: "消极新闻",
  background: "中性与待判断",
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

export function readableExcerpt(text: string | null | undefined): string {
  const value = text?.trim() ?? "";
  const chineseCount = (value.match(/[一-龥]/g) ?? []).length;
  const digitCount = (value.match(/\d/g) ?? []).length;
  if (chineseCount < 12 || digitCount > chineseCount) return "";
  return value.length > 320 ? `${value.slice(0, 320)}…` : value;
}

export function buildResearchMarkdown(board: ResearchBoard): string {
  const evidenceById = new Map(board.evidence.map((item) => [item.evidence_id, item]));
  const lines = [
    `# ${board.company.display_name}（${board.company.stock_code}）近期新闻简报`,
    "",
    `- 研究目标：${board.question}`,
    `- 生成时间：${formatDate(board.created_at)}`,
    `- 新闻数量：${board.coverage.direct_material_count}`,
    `- 情绪输入：FinCUGE 分析新闻标题`,
    "",
  ];
  if (board.coverage.published_before) {
    lines.splice(3, 0, `- 公开时间截止：${formatDate(board.coverage.published_before)}（按来源发布时间）`);
  }

  for (const [perspective, title] of Object.entries(perspectiveLabels)) {
    lines.push(`## ${title}`, "");
    const claims = board.claims.filter((claim) => board.perspectives[claim.claim_id] === perspective);
    if (!claims.length) lines.push("暂无此类新闻。", "");
    for (const claim of claims) {
      const article = claim.evidence_ids.map((id) => evidenceById.get(id)).find((item) => item?.kind === "news_article");
      lines.push(`### ${article?.title ?? String(claim.value ?? claim.predicate)}`, "");
      const excerpt = readableExcerpt((article?.text ?? "").split("\n").slice(1).join("\n"));
      if (excerpt) lines.push(excerpt, "");
      if (article) {
        lines.push(`来源：${article.source}${article.published_at ? ` · ${formatDate(article.published_at)}` : ""}`);
        if (article.url) lines.push(`[查看原文](${article.url})`);
      }
      lines.push("");
    }
  }

  if (board.unknowns.length) {
    lines.push("## 待补充材料", "");
    for (const unknown of board.unknowns) {
      lines.push(`### ${unknownLabel(unknown.predicate)}`);
      for (const limitation of unknown.limitations) lines.push(`- ${limitation}`);
      lines.push("");
    }
  }
  return lines.join("\n");
}
