import test from "node:test";
import assert from "node:assert/strict";
import {
  buildResearchMarkdown,
  endOfShanghaiDate,
  readableExcerpt,
  shanghaiDateInput,
  unknownLabel,
} from "../lib/researchBrief.ts";

const board = {
  board_id: `board:${"a".repeat(32)}`,
  status: "partial",
  company: {
    company_id: "cn_share:300750",
    stock_code: "300750",
    display_name: "宁德时代",
    name_source: "user_provided",
    enabled: true,
    created_at: "2026-12-08T00:00:00Z",
    updated_at: "2026-12-08T00:00:00Z",
    news_count: 2,
  },
  question: "有哪些积极、压力与未知？",
  created_at: "2026-12-08T00:00:00Z",
  input_manifest_hash: "b".repeat(64),
  claims: [{
    claim_id: "claim:1",
    claim_type: "source_statement",
    support_status: "supported",
    subject: "宁德时代",
    predicate: "positive_source_expression",
    value: "宁德时代完成合作备案",
    period: null,
    evidence_ids: ["news:1:article"],
    quote_start: 0,
    quote_end: 10,
    limitations: ["只表示来源表述"],
  }],
  perspectives: { "claim:1": "positive" },
  decisions: { "claim:1": "hint" },
  evidence: [{
    evidence_id: "news:1:article",
    kind: "news_article",
    title: "宁德时代完成合作备案",
    source: "真实来源",
    source_locator: "https://example.com/article",
    url: "https://example.com/article",
    published_at: "2026-12-08T00:00:00Z",
    text: "宁德时代完成合作备案",
    value: null,
    limitations: [],
  }],
  comparisons: [],
  unknowns: [{
    claim_id: "claim:unknown",
    claim_type: "unknown",
    support_status: "unknown",
    subject: "宁德时代",
    predicate: "source_independence",
    value: null,
    period: null,
    evidence_ids: [],
    quote_start: null,
    quote_end: null,
    limitations: ["转载关系尚未核查"],
  }],
  coverage: {
    direct_material_count: 1,
    direct_candidate_count: 2,
    upstream_only_count: 0,
    publisher_counts: { 真实来源: 1 },
    model_decision_counts: { hint: 1 },
    comparison_count: 0,
    earliest_published_at: null,
    latest_published_at: null,
    excluded_low_relevance_count: 1,
  },
  limitations: ["不构成投资建议"],
  trace_id: "trace-1",
};

test("research Markdown exports real claims, citations and gaps without balancing content", () => {
  const markdown = buildResearchMarkdown(board);
  assert.match(markdown, /宁德时代完成合作备案/);
  assert.match(markdown, /https:\/\/example.com\/article/);
  assert.match(markdown, /来源独立性未核查/);
  assert.match(markdown, /暂无此类新闻/);
  assert.match(markdown, /情绪输入：FinCUGE 分析新闻标题/);
  assert.doesNotMatch(markdown, /数值与口径|解释边界|补造|企业经营评级/);
});

test("unknown labels keep unrecognized future predicates visible", () => {
  assert.equal(unknownLabel("content_scope"), "正文覆盖有限");
  assert.equal(unknownLabel("new_future_gap"), "new_future_gap");
});

test("research cutoff includes the entire Shanghai date and round-trips snapshot values", () => {
  const cutoff = endOfShanghaiDate("2026-12-08");
  assert.equal(cutoff, "2026-12-08T15:59:59.999Z");
  assert.equal(shanghaiDateInput(cutoff), "2026-12-08");
  assert.throws(() => endOfShanghaiDate("2026-02-30"), /有效日期/);
  assert.equal(shanghaiDateInput(null), "");
  const markdown = buildResearchMarkdown({
    ...board,
    coverage: { ...board.coverage, published_before: cutoff },
  });
  assert.match(markdown, /公开时间截止/);
  assert.match(markdown, /按来源发布时间/);
});


test("research cards hide unreadable numeric table fragments and keep news summaries", () => {
  assert.equal(readableExcerpt("0.09 -9584.73 002142 601939 600036"), "");
  assert.equal(readableExcerpt("招商银行发布半年度利润分配方案，拟向股东派发现金红利。"), "招商银行发布半年度利润分配方案，拟向股东派发现金红利。");
});
