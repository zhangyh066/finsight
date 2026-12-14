import { AgentWorkspace } from "../../components/AgentWorkspace";

export default async function AgentPage({ searchParams }: {
  searchParams: Promise<{ q?: string; conversation?: string; run_id?: string }>;
}) {
  const { q, conversation, run_id: runId } = await searchParams;
  return (
    <>
      <div className="page-title">
        <h1>AI 财经助手</h1>
        <p>Agent 负责调用工具和整理证据，不负责创造金融事实。缺失与未知会同时展示。</p>
      </div>
      <AgentWorkspace initialQuestion={q} initialConversationId={conversation} initialRunId={runId} />
    </>
  );
}
