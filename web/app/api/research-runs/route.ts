import { NextResponse } from "next/server";
import { apiFetch } from "../../../lib/api";

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const result = await apiFetch("/api/finsight/research/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    return NextResponse.json(result, { status: 202 });
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "研究任务启动失败" }, { status: 502 });
  }
}

export async function GET(request: Request) {
  try {
    const runId = new URL(request.url).searchParams.get("run_id");
    if (!runId) return NextResponse.json({ error: "缺少 run_id" }, { status: 400 });
    const result = await apiFetch(`/api/finsight/research/runs/${encodeURIComponent(runId)}`);
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "研究进度读取失败" }, { status: 502 });
  }
}
