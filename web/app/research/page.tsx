import { ResearchBoardWorkspace } from "../../components/ResearchBoardWorkspace";
import { apiFetch, type CompanyWatchItem } from "../../lib/api";

export const dynamic = "force-dynamic";

export default async function ResearchPage({ searchParams }: {
  searchParams: Promise<{ code?: string; board_id?: string; run_id?: string }>;
}) {
  const { code, board_id: boardId, run_id: runId } = await searchParams;
  const companies = await apiFetch<CompanyWatchItem[]>("/api/finsight/companies");
  return (
    <>
      <div className="page-title">
        <h1>证据研究简报</h1>
        <p>输入企业代码和你关心的问题，系统自动完成公开材料采集、模型分析与证据整理。结果可回放、比较和继续追问，不需要手动维护流水线。</p>
      </div>
      <ResearchBoardWorkspace companies={companies} initialStockCode={code} initialBoardId={boardId} initialRunId={runId} />
    </>
  );
}
