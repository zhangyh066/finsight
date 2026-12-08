import { NextResponse } from "next/server";
import { apiFetch } from "../../../lib/api";

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const result = await apiFetch("/api/finsight/research/board", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "研究板生成失败" }, { status: 502 });
  }
}

export async function GET(request: Request) {
  try {
    const boardId = new URL(request.url).searchParams.get("board_id");
    if (!boardId) return NextResponse.json({ error: "缺少 board_id" }, { status: 400 });
    const result = await apiFetch(`/api/finsight/research/boards/${encodeURIComponent(boardId)}`);
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "快照回放失败" }, { status: 502 });
  }
}
