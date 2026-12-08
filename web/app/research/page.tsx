import { ResearchBoardWorkspace } from "../../components/ResearchBoardWorkspace";
import { apiFetch, type CompanyWatchItem } from "../../lib/api";

export const dynamic = "force-dynamic";

export default async function ResearchPage() {
  const companies = await apiFetch<CompanyWatchItem[]>("/api/finsight/companies");
  return (
    <>
      <div className="page-title">
        <h1>证据研究板</h1>
        <p>把积极、压力、背景和未知分开放置。每条结论都能回到原文，每组数值都先检查主体、指标、期间和单位。</p>
      </div>
      <ResearchBoardWorkspace companies={companies} />
    </>
  );
}
