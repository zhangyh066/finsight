import { AgentWorkspace } from "../../components/AgentWorkspace";

export default function AgentPage() {
  return (
    <>
      <div className="page-title">
        <span className="eyebrow">AI RESEARCH ASSISTANT</span>
        <h1>AI 财经助手</h1>
        <p>Agent 负责调用工具和整理证据，不负责创造金融事实。缺失与未知会同时展示。</p>
      </div>
      <AgentWorkspace />
    </>
  );
}
