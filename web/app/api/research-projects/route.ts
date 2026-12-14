import { NextResponse } from "next/server";
import { apiFetch } from "../../../lib/api";

export async function GET(request: Request) {
  try {
    const runId = new URL(request.url).searchParams.get("run_id");
    const path = runId
      ? `/api/finsight/research/projects/${encodeURIComponent(runId)}`
      : "/api/finsight/research/projects";
    const result = await apiFetch(path);
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "研究项目读取失败" }, { status: 502 });
  }
}

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const runId = String(body.run_id ?? "");
    if (!runId) return NextResponse.json({ error: "缺少 run_id" }, { status: 400 });
    const result = await apiFetch(`/api/finsight/research/projects/${encodeURIComponent(runId)}/artifact`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: body.title ?? null }),
    });
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "Artifact 创建失败" }, { status: 502 });
  }
}
