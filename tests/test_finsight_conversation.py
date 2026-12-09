import json

import httpx

from app.adapters.fincuge_client import FinCUGEAdapter
from app.finsight.conversation import ConversationResolver, QwenBaseQueryRewriter
from app.finsight.models import AgentConversationContext


ALIASES = {"宁德时代": ["宁德时代", "300750"], "比亚迪": ["比亚迪", "002594"]}


def context():
    return AgentConversationContext(
        active_company_name="宁德时代",
        active_stock_code="300750",
        focused_evidence_ids=["news:" + "1" * 24 + ":article"],
        last_resolved_question="宁德时代近期经营怎么样？",
    )


class FakeRewriter:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = 0

    def rewrite(self, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def test_base_model_can_complete_a_contextual_query_without_generating_answer():
    rewriter = FakeRewriter({
        "standalone_query": "宁德时代近期有哪些后续报道？",
        "needs_clarification": False,
        "inherit_time": True,
    })
    resolved = ConversationResolver(rewriter).resolve(
        "继续说刚才那个事情", context(), [], ALIASES
    )

    assert rewriter.calls == 1
    assert resolved.method == "qwen3_base"
    assert resolved.status == "applied"
    assert "宁德时代" in resolved.query
    assert resolved.inherit_time is True


def test_model_query_that_drops_active_company_is_rejected():
    rewriter = FakeRewriter({"standalone_query": "比亚迪近期有什么新闻？"})
    resolved = ConversationResolver(rewriter).resolve(
        "继续说刚才那个事情", context(), [], ALIASES
    )

    assert resolved.status == "needs_clarification"
    assert "丢失" in resolved.reason


def test_model_cannot_introduce_an_unknown_evidence_id():
    rewriter = FakeRewriter({
        "standalone_query": f"查询宁德时代新闻 news:{'f' * 24}",
    })
    resolved = ConversationResolver(rewriter).resolve(
        "继续说刚才那个事情", context(), [], ALIASES
    )

    assert resolved.status == "needs_clarification"
    assert "证据 ID" in resolved.reason


def test_model_failure_requires_clarification_instead_of_ambiguous_retrieval():
    resolved = ConversationResolver(FakeRewriter(error=RuntimeError("offline"))).resolve(
        "继续说刚才那个事情", context(), [], ALIASES
    )

    assert resolved.status == "needs_clarification"
    assert "本地查询改写不可用" in resolved.reason


def test_qwen_prompt_contains_structured_turns_not_full_evidence_text():
    captured = {}

    class Adapter:
        def base_generate(self, messages, max_new_tokens):
            captured["messages"] = messages
            captured["max_new_tokens"] = max_new_tokens
            return {
                "model": "qwen3-base-no-adapter",
                "text": "```json\n{\"standalone_query\":\"宁德时代后续报道\",\"needs_clarification\":false}\n```",
            }

    result = QwenBaseQueryRewriter(Adapter()).rewrite(
        "继续说说", context(), [], ALIASES
    )

    assert result["standalone_query"] == "宁德时代后续报道"
    assert captured["max_new_tokens"] == 220
    assert "不得回答研究问题" in captured["messages"][0]["content"]
    payload = json.loads(captured["messages"][1]["content"])
    assert payload["context"]["active_company_name"] == "宁德时代"
    assert "evidence_text" not in captured["messages"][1]["content"]


def test_fincuge_base_adapter_requires_explicit_no_adapter_response():
    def handler(request):
        assert request.url.path == "/api/base/generate"
        payload = json.loads(request.content)
        assert payload["messages"][0]["role"] == "system"
        return httpx.Response(200, json={
            "status": "completed", "adapter": "none",
            "model": "qwen3-base-no-adapter", "text": "{\"standalone_query\":\"宁德时代后续\"}",
        })

    adapter = FinCUGEAdapter("http://fincuge", transport=httpx.MockTransport(handler))
    result = adapter.base_generate([{"role": "system", "content": "只改写查询"}, {"role": "user", "content": "测试"}])
    assert result["adapter"] == "none"
    assert result["text"]


def test_rule_rewrite_replaces_whole_company_phrase_without_duplication():
    resolved = ConversationResolver().resolve(
        "这家公司有什么需要担心的？", context(), [], ALIASES
    )

    assert resolved.method == "rules"
    assert "宁德时代公司" not in resolved.query
    assert "宁德时代有什么需要担心的？" == resolved.query
