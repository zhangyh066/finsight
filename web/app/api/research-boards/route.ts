import { NextResponse } from "next/server";
import { apiFetch } from "../../../lib/api";

export async function GET(request: Request) {
  try {
    const stockCode = new URL(request.url).searchParams.get("stock_code");
    if (!stockCode) return NextResponse.json({ error: "缺少 stock_code" }, { status: 400 });
    const result = await apiFetch(`/api/finsight/research/boards?stock_code=${encodeURIComponent(stockCode)}`);
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "快照列表读取失败" }, { status: 502 });
  }
}

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const result = await apiFetch("/api/finsight/research/boards/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "快照差异比较失败" }, { status: 502 });
  }
}
