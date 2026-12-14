import { NextRequest, NextResponse } from "next/server";
import { apiFetch, type AgentResponse } from "../../../lib/api";
import { normalizeAgentRequest } from "../../../lib/agentRequest";

export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  try {
    const parsed = normalizeAgentRequest(await request.json());
    if (!parsed.ok) {
      return NextResponse.json({ error: parsed.error }, { status: 422 });
    }
    const response = await apiFetch<AgentResponse>("/api/finsight/agent/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(parsed.value),
    });
    return NextResponse.json(response);
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Agent 服务暂时不可用" },
      { status: 502 },
    );
  }
}
