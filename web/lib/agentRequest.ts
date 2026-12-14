export interface AgentRequestBody {
  question: string;
  top_k: number;
  conversation_id?: string | null;
  research_run_id?: string | null;
}

export function normalizeAgentRequest(body: Record<string, unknown>):
  { ok: true; value: AgentRequestBody } | { ok: false; error: string } {
  if (typeof body.question !== "string" || !body.question.trim() || body.question.length > 2000) {
    return { ok: false, error: "question 必须为 1–2000 字符的文本" };
  }
  const topK = body.top_k === undefined ? 5 : Number(body.top_k);
  if (!Number.isInteger(topK) || topK < 1 || topK > 10) {
    return { ok: false, error: "top_k 必须为 1–10 的整数" };
  }
  if (
    body.conversation_id !== undefined && body.conversation_id !== null
    && (typeof body.conversation_id !== "string" || !/^conv:[0-9a-f]{32}$/.test(body.conversation_id))
  ) {
    return { ok: false, error: "conversation_id 格式无效" };
  }
  if (
    body.research_run_id !== undefined && body.research_run_id !== null
    && (typeof body.research_run_id !== "string" || !/^research_run:[0-9a-f]{32}$/.test(body.research_run_id))
  ) {
    return { ok: false, error: "research_run_id 格式无效" };
  }
  return {
    ok: true,
    value: {
      question: body.question.trim(),
      top_k: topK,
      conversation_id: body.conversation_id as string | null | undefined,
      research_run_id: body.research_run_id as string | null | undefined,
    },
  };
}
