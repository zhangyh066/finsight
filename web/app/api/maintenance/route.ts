import { NextResponse } from "next/server";
import { apiFetch } from "../../../lib/api";

export async function POST() {
  try {
    const result = await apiFetch("/api/finsight/maintenance/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "维护处理失败" }, { status: 502 });
  }
}
