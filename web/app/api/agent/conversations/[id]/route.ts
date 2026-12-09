import { NextRequest, NextResponse } from "next/server";
import { apiFetch, type AgentResponse } from "../../../../../lib/api";

export const dynamic = "force-dynamic";

export async function GET(_request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^conv:[0-9a-f]{32}$/.test(id)) {
    return NextResponse.json({ error: "conversation_id 格式无效" }, { status: 422 });
  }
  try {
    const turns = await apiFetch<AgentResponse[]>(`/api/finsight/agent/conversations/${id}`);
    return NextResponse.json(turns);
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "对话历史暂时不可用" },
      { status: 502 },
    );
  }
}
