import { NextResponse } from "next/server";
import { apiFetch, type EvaluationReport } from "../../../../lib/api";

export const dynamic = "force-dynamic";

export async function GET() {
  try {
    const response = await apiFetch<EvaluationReport>("/api/finsight/evaluation/metrics");
    return NextResponse.json(response);
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "人工评估指标暂时不可用" },
      { status: 502 },
    );
  }
}
