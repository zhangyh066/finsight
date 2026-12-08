import { NextResponse } from "next/server";
import { apiFetch } from "../../../lib/api";

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const result = await apiFetch("/api/finsight/stock-news/collections", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stock_code: body.stock_code, limit: body.limit ?? 100 }),
    });
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "个股新闻采集失败" }, { status: 502 });
  }
}
