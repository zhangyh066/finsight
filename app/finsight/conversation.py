import json
import re

from app.finsight.models import AgentConversationContext, AgentQueryRewrite


FOLLOW_UP_MARKERS = re.compile(
    r"它|这家|该公司|这家公司|刚才|上面|前两|前两篇|第[一二三四五12345]条|"
    r"继续|接着|再说|然后呢|后续|时间不变|换成|还是看"
)
TIME_MARKERS = re.compile(
    r"20\d{2}年|最近|近期|今天|本周|近一周|近一个月|近\d+天|去年|前年"
)
COMPANY_REFERENCE = re.compile(r"它|该公司|这家公司|这家")
FOLLOW_UP_TOPIC = re.compile(r"风险|压力|后续|财务|新闻|事件|时间线|经营|报道|利润|营收|现金流")


def company_matches(question, entity_aliases):
    folded = question.casefold()
    return [
        name for name, aliases in entity_aliases.items()
        if any(alias.casefold() in folded for alias in aliases)
    ]


class ConversationResolver:
    def __init__(self, rewriter=None):
        self.rewriter = rewriter

    @staticmethod
    def _not_needed(question):
        return AgentQueryRewrite(status="not_needed", method="none", query=question)

    @staticmethod
    def _clarify(question, reason):
        return AgentQueryRewrite(
            status="needs_clarification",
            method="none",
            query=question,
            reason=reason,
        )

    def _rule_rewrite(self, question, context, entity_aliases):
        if context is None:
            return None
        contextual = bool(FOLLOW_UP_MARKERS.search(question))
        explicit = company_matches(question, entity_aliases)
        if not contextual and explicit:
            return None

        resolved = question
        changed = False
        evidence_ids = [
            evidence_id for evidence_id in context.focused_evidence_ids
            if evidence_id.startswith("news:")
        ]
        ordinal_match = re.search(r"第([一二三四五12345])(?:条|篇)", question)
        if ordinal_match:
            index = "一二三四五12345".index(ordinal_match.group(1)) % 5
            if index >= len(evidence_ids):
                return self._clarify(question, "上一轮没有对应序号的新闻证据，请明确 news_id。")
            resolved = f"查询新闻 {evidence_ids[index]}"
            changed = True
        elif re.search(r"前两(?:条|篇)?", question):
            if len(evidence_ids) < 2:
                return self._clarify(question, "上一轮不足两篇新闻证据，无法进行对比。")
            resolved = f"对比 {evidence_ids[0]} 和 {evidence_ids[1]}"
            changed = True

        inherited_company = False
        if not changed:
            if explicit:
                pass
            elif COMPANY_REFERENCE.search(question) and context.active_company_name:
                resolved = COMPANY_REFERENCE.sub(context.active_company_name, question)
                inherited_company = True
            elif contextual and context.active_company_name and FOLLOW_UP_TOPIC.search(question):
                resolved = f"{context.active_company_name}{question}"
                inherited_company = True
            elif COMPANY_REFERENCE.search(question):
                return self._clarify(question, "当前对话没有可继承的明确企业，请写出企业名称或股票代码。")

        inherit_time = bool(
            context.start_at and context.end_at and not TIME_MARKERS.search(question)
            and (inherited_company or explicit and contextual or re.search(r"时间不变|同样|还是", question))
        )
        if changed or inherited_company or inherit_time:
            return AgentQueryRewrite(
                status="applied",
                method="rules",
                query=resolved,
                reason="按上一轮企业、证据序号或时间范围补全查询",
                inherit_time=inherit_time,
            )
        return None

    def resolve(self, question, context, history, entity_aliases):
        if context is None and FOLLOW_UP_MARKERS.search(question):
            return self._clarify(question, "当前对话没有可继承的研究上下文，请明确企业、事件或材料。")
        ruled = self._rule_rewrite(question, context, entity_aliases)
        if ruled is not None:
            return ruled
        if context is None or not FOLLOW_UP_MARKERS.search(question):
            return self._not_needed(question)
        if self.rewriter is None:
            return self._clarify(question, "无法明确这句追问的研究对象，请补充企业、事件或新闻 ID。")
        try:
            candidate = self.rewriter.rewrite(
                question=question,
                context=context,
                history=history,
                entity_aliases=entity_aliases,
            )
        except Exception as exc:
            return self._clarify(
                question,
                f"本地查询改写不可用（{type(exc).__name__}），请补充明确研究对象后重试。",
            )
        if candidate.get("needs_clarification"):
            return self._clarify(question, "这句追问存在歧义，请明确要查询的企业、事件或材料。")
        resolved = " ".join(str(candidate.get("standalone_query", "")).split()).strip(" ？?。")
        error = self._validate_model_query(resolved, question, context, history, entity_aliases)
        if error:
            return self._clarify(question, f"本地查询改写未通过校验：{error}。请补充明确研究对象。")
        return AgentQueryRewrite(
            status="applied",
            method="qwen3_base",
            query=resolved,
            reason="原始 Qwen3 仅改写查询，企业和证据标识已通过本地校验",
            model=candidate.get("model") or "qwen3-base-no-adapter",
            inherit_time=bool(candidate.get("inherit_time")) and not TIME_MARKERS.search(question),
        )

    @staticmethod
    def _validate_model_query(resolved, question, context, history, entity_aliases):
        if not resolved or len(resolved) > 2000:
            return "独立查询为空或超长"
        if re.search(r"https?://|[\r\n]", resolved):
            return "查询包含不允许的链接或换行"
        allowed_ids = set(context.focused_evidence_ids)
        for response in history:
            if response.conversation_context is not None:
                allowed_ids.update(response.conversation_context.focused_evidence_ids)
        generated_ids = set(re.findall(r"(?:news|event):[0-9a-f]{24}(?::article|:archive)?", resolved))
        if not generated_ids.issubset(allowed_ids):
            return "查询包含上下文之外的证据 ID"
        if not company_matches(question, entity_aliases) and context.active_company_name:
            aliases = entity_aliases.get(context.active_company_name, [context.active_company_name])
            if not any(alias.casefold() in resolved.casefold() for alias in aliases):
                return "查询丢失了上一轮研究企业"
        return None


class QwenBaseQueryRewriter:
    def __init__(self, adapter, enabled=True):
        self.adapter = adapter
        self.enabled = enabled

    def rewrite(self, question, context, history, entity_aliases):
        if not self.enabled:
            raise RuntimeError("qwen3_base_rewrite_disabled")
        recent_turns = [
            {
                "question": response.question,
                "resolved_question": response.resolved_question or response.question,
                "evidence": [
                    {"evidence_id": item.evidence_id, "title": item.title}
                    for item in response.evidence
                ],
            }
            for response in history[-4:]
        ]
        payload = {
            "current_question": question,
            "context": context.model_dump(mode="json"),
            "recent_turns": recent_turns,
            "known_company_aliases": entity_aliases,
        }
        messages = [
            {
                "role": "system",
                "content": (
                    "你是财经检索查询改写器，不是问答模型。只根据当前问题和给定对话状态，"
                    "把追问改写成可独立检索的中文问题。不得回答研究问题，不得添加新闻、事实、"
                    "财务数字、企业或证据 ID。若当前问题没有明确切换企业且 context.active_company_name "
                    "非空，standalone_query 必须逐字包含该企业全名，不得只写“它”“接下来”或“后续”。"
                    "保留用户明确的企业切换和时间变化；沿用上一轮时间时设 inherit_time=true，"
                    "除非查询已明确写出相同时间范围。有歧义则请求澄清。"
                    "只输出 JSON：{\"standalone_query\":\"...\",\"needs_clarification\":false,"
                    "\"inherit_time\":false}。示例：上下文企业为宁德时代，输入“后续呢”，"
                    "输出 {\"standalone_query\":\"宁德时代后续有哪些相关报道？\","
                    "\"needs_clarification\":false,\"inherit_time\":true}。"
                ),
            },
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        result = self.adapter.base_generate(messages, max_new_tokens=220)
        text = result["text"].strip()
        if text.startswith("```"):
            text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        candidate = json.loads(text)
        if not isinstance(candidate, dict):
            raise ValueError("rewrite_not_object")
        candidate["model"] = result.get("model") or "qwen3-base-no-adapter"
        return candidate
