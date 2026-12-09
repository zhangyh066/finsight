import { ResearchBoardWorkspace } from "../../components/ResearchBoardWorkspace";
import { apiFetch, type CompanyWatchItem } from "../../lib/api";

export const dynamic = "force-dynamic";

export default async function ResearchPage({ searchParams }: {
  searchParams: Promise<{ code?: string; board_id?: string }>;
}) {
  const { code, board_id: boardId } = await searchParams;
  const companies = await apiFetch<CompanyWatchItem[]>("/api/finsight/companies");
  return (
    <>
      <div className="page-title">
        <h1>证据研究简报</h1>
        <p>从真实公司材料中梳理积极、压力、背景与未知。默认隔离行情噪声，每项结论都能回到原文，并可导出或回放同一快照。</p>
      </div>
      <ResearchBoardWorkspace companies={companies} initialStockCode={code} initialBoardId={boardId} />
    </>
  );
}
