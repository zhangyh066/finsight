import { NextRequest, NextResponse } from "next/server";
import { apiFetch, type EvaluationReviewResponse } from "../../../../lib/api";

export const dynamic = "force-dynamic";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function section(parent: Record<string, unknown>, key: string): Record<string, unknown> {
  const value = parent[key];
  if (value === undefined) return {};
  if (!isRecord(value)) throw new Error(`${key} 必须是对象`);
  return value;
}

function errorStatus(error: unknown): number {
  const message = error instanceof Error ? error.message : "";
  const match = /^API (\d{3})/.exec(message);
  return match ? Number(match[1]) : 502;
}

export async function POST(request: NextRequest) {
  let payload: Record<string, unknown>;
  try {
    const body: unknown = await request.json();
    if (!isRecord(body)) throw new Error("请求必须是 JSON 对象");
    if (typeof body.news_id !== "string" || !/^news:[0-9a-f]{24}$/.test(body.news_id)) {
      throw new Error("news_id 无效");
    }
    if (typeof body.content_hash !== "string" || !/^[0-9a-f]{64}$/.test(body.content_hash)) {
      throw new Error("content_hash 无效");
    }
    if (typeof body.reviewer !== "string" || !body.reviewer.trim() || body.reviewer.length > 100) {
      throw new Error("reviewer 必须为 1–100 字符的实际人工标识");
    }
    if (!["needs_review", "reviewed", "adjudicated"].includes(String(body.status))) {
      throw new Error("评审状态无效");
    }
    if (body.review_notes !== null && body.review_notes !== undefined &&
      (typeof body.review_notes !== "string" || body.review_notes.length > 3000)) {
      throw new Error("review_notes 无效");
    }
    if (body.guidelines_version !== "finsight-eval-v1") {
      throw new Error("guidelines_version 无效");
    }
    if (!isRecord(body.human_labels)) throw new Error("human_labels 必须是对象");
    const labels = body.human_labels;
    const emotion = section(labels, "emotion");
    const newscat = section(labels, "newscat");
    const entity = section(labels, "entity");
    payload = {
      news_id: body.news_id,
      content_hash: body.content_hash,
      status: body.status,
      reviewer: body.reviewer.trim(),
      review_notes: body.review_notes ?? null,
      guidelines_version: body.guidelines_version,
      human_labels: {
        emotion: { label: emotion.label ?? null, notes: emotion.notes ?? null },
        newscat: {
          label: newscat.label ?? null,
          product_category: newscat.product_category ?? null,
          notes: newscat.notes ?? null,
        },
        entity: {
          text: entity.text ?? null,
          entity_type: entity.entity_type ?? null,
          notes: entity.notes ?? null,
        },
      },
    };
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "评审请求格式无效" },
      { status: 422 },
    );
  }

  try {
    const response = await apiFetch<EvaluationReviewResponse>("/api/finsight/evaluation/review", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return NextResponse.json(response);
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "人工评估服务暂时不可用" },
      { status: errorStatus(error) },
    );
  }
}
