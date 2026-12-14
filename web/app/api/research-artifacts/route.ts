import { NextResponse } from "next/server";
import { apiFetch } from "../../../lib/api";

export async function GET(request: Request) {
  try {
    const artifactId = new URL(request.url).searchParams.get("artifact_id");
    if (!artifactId) return NextResponse.json({ error: "缺少 artifact_id" }, { status: 400 });
    const result = await apiFetch(`/api/finsight/research/artifacts/${encodeURIComponent(artifactId)}`);
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "Artifact 读取失败" }, { status: 502 });
  }
}

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const artifactId = String(body.artifact_id ?? "");
    if (!artifactId) return NextResponse.json({ error: "缺少 artifact_id" }, { status: 400 });
    const result = await apiFetch(`/api/finsight/research/artifacts/${encodeURIComponent(artifactId)}/annotations`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ author: body.author, text: body.text }),
    });
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "研究批注保存失败" }, { status: 502 });
  }
}
