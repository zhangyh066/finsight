import { NextResponse } from "next/server";

const API_BASE = process.env.FINSIGHT_API_BASE_URL ?? "http://127.0.0.1:8100";

export async function GET(request: Request) {
  try {
    const params = new URL(request.url).searchParams;
    const artifactId = params.get("artifact_id");
    if (!artifactId) return NextResponse.json({ error: "缺少 artifact_id" }, { status: 400 });
    const download = params.get("download") === "true" ? "?download=true" : "";
    const response = await fetch(
      `${API_BASE}/api/finsight/research/artifacts/${encodeURIComponent(artifactId)}/export${download}`,
      { cache: "no-store" },
    );
    const body = await response.text();
    if (!response.ok) {
      let detail = body.slice(0, 240);
      try { detail = JSON.parse(body).detail ?? detail; } catch { /* 上游非 JSON 错误 */ }
      return NextResponse.json({ error: detail }, { status: response.status });
    }
    return new NextResponse(body, {
      headers: {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Security-Policy": response.headers.get("Content-Security-Policy") ?? "default-src 'none'",
        "X-Content-Type-Options": "nosniff",
        ...(response.headers.get("Content-Disposition")
          ? { "Content-Disposition": response.headers.get("Content-Disposition") as string }
          : {}),
      },
    });
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "Artifact 导出失败" }, { status: 502 });
  }
}
