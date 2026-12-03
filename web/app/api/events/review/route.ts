import { NextRequest, NextResponse } from "next/server";
import { apiFetch, type EventReviewResponse } from "../../../../lib/api";

export const dynamic = "force-dynamic";

function errorStatus(error: unknown): number {
  const match = /^API (\d{3})/.exec(error instanceof Error ? error.message : "");
  return match ? Number(match[1]) : 502;
}

export async function POST(request: NextRequest) {
  let payload: Record<string, unknown>;
  try {
    const body = await request.json() as Record<string, unknown>;
    if (typeof body.candidate_id !== "string" || !/^candidate:[0-9a-f]{24}$/.test(body.candidate_id)) {
      throw new Error("candidate_id 无效");
    }
    if (!["confirm", "reject"].includes(String(body.action))) throw new Error("复核动作无效");
    if (typeof body.reviewer !== "string" || !body.reviewer.trim() || body.reviewer.length > 100) {
      throw new Error("reviewer 必须为 1–100 字符的实际人工标识");
    }
    if (typeof body.verification_notes !== "string" || body.verification_notes.trim().length < 10 || body.verification_notes.length > 3000) {
      throw new Error("verification_notes 必须为 10–3000 字符");
    }
    if (body.event_title !== null && body.event_title !== undefined && typeof body.event_title !== "string") {
      throw new Error("event_title 无效");
    }
    if (typeof body.event_type !== "string" || body.event_type.length > 100) throw new Error("event_type 无效");
    payload = {
      candidate_id: body.candidate_id,
      action: body.action,
      event_title: typeof body.event_title === "string" ? body.event_title.trim() || null : null,
      event_type: body.event_type,
      reviewer: body.reviewer.trim(),
      verification_notes: body.verification_notes.trim(),
    };
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "复核请求格式无效" }, { status: 422 });
  }

  try {
    const response = await apiFetch<EventReviewResponse>("/api/finsight/events/review", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return NextResponse.json(response);
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "事件复核服务暂时不可用" },
      { status: errorStatus(error) },
    );
  }
}
