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
        <h1>公司近期新闻</h1>
        <p>输入六位股票代码，自动汇总近期最多 100 条新闻和公告，由 FinCUGE 分析标题情绪。点击新闻即可查看摘要和原文。</p>
      </div>
      <ResearchBoardWorkspace companies={companies} initialStockCode={code} initialBoardId={boardId} initialRunId={runId} />
    </>
  );
}
