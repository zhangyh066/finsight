import { NextRequest, NextResponse } from "next/server";
import { apiFetch, type AgentResponse } from "../../../lib/api";

export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  try {
    const body = await request.json() as { question?: unknown; top_k?: unknown; conversation_id?: unknown };
    if (typeof body.question !== "string" || !body.question.trim() || body.question.length > 2000) {
      return NextResponse.json({ error: "question 必须为 1–2000 字符的文本" }, { status: 422 });
    }
    const topK = body.top_k === undefined ? 5 : Number(body.top_k);
    if (!Number.isInteger(topK) || topK < 1 || topK > 10) {
      return NextResponse.json({ error: "top_k 必须为 1–10 的整数" }, { status: 422 });
    }
    if (
      body.conversation_id !== undefined
      && (typeof body.conversation_id !== "string" || !/^conv:[0-9a-f]{32}$/.test(body.conversation_id))
    ) {
      return NextResponse.json({ error: "conversation_id 格式无效" }, { status: 422 });
    }
    const response = await apiFetch<AgentResponse>("/api/finsight/agent/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: body.question.trim(),
        top_k: topK,
        conversation_id: body.conversation_id,
      }),
    });
    return NextResponse.json(response);
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Agent 服务暂时不可用" },
      { status: 502 },
    );
  }
}
