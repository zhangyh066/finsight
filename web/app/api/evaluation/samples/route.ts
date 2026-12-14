import { NextResponse } from "next/server";
import { apiFetch } from "../../../../lib/api";

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const result = await apiFetch("/api/finsight/evaluation/samples", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "盲审样本创建失败" }, { status: 502 });
  }
}

export async function GET(request: Request) {
  try {
    const sampleId = new URL(request.url).searchParams.get("sample_id");
    if (!sampleId) return NextResponse.json({ error: "缺少 sample_id" }, { status: 400 });
    const result = await apiFetch(`/api/finsight/evaluation/samples/${encodeURIComponent(sampleId)}`);
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "盲审样本读取失败" }, { status: 502 });
  }
}
