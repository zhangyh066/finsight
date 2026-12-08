import { NextResponse } from "next/server";
import { apiFetch } from "../../../lib/api";

export async function PUT(request: Request) {
  try {
    const body = await request.json();
    const result = await apiFetch(`/api/finsight/companies/${encodeURIComponent(body.stock_code)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ display_name: body.display_name, enabled: true }),
    });
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "企业保存失败" }, { status: 502 });
  }
}

export async function DELETE(request: Request) {
  try {
    const body = await request.json();
    const result = await apiFetch(`/api/finsight/companies/${encodeURIComponent(body.stock_code)}`, {
      method: "DELETE",
    });
    return NextResponse.json(result);
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "企业停用失败" }, { status: 502 });
  }
}
