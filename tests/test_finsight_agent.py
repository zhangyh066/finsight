from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.agent import AgentPlanner, FinSightAgent
from app.finsight.agent_store import AgentRepository
from app.finsight.agent_tools import AgentError, AgentTools
from app.finsight.company_store import CompanyRepository
from app.finsight.event_store import EventRepository
from app.finsight.events import FinSightEventService
from app.finsight.models import AgentAskRequest, AgentClaim, EventCandidate, RetrievalHit, RetrievalResponse
from app.finsight.router import create_finsight_router
from app.finsight.rss import parse_feed
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)


def make_news(name, title, content, published="2026-11-27 09:30:00"):
    payload = f"""<rss version="2.0"><channel><item><title>{title}</title>
    <link>https://www.chinanews.com.cn/{name}</link><pubDate>{published}</pubDate>
    <description>{content}</description></item></channel></rss>""".encode()
    source = SOURCES[2].model_copy(update={"allowed_item_hosts": frozenset({"www.chinanews.com.cn"})})
    records, errors, _ = parse_feed(payload, source, NOW)
    assert not errors
    return records[0]


class FakeRetrieval:
    def search(self, records, query, top_k=5, **kwargs):
        if "人工智能" in query:
            selected = [record for record in records if "人工智能" in record.title]
            lexical = 1
            semantic = 0.8
        elif "利润" in query:
            selected = [record for record in records if "利润" in record.title]
            lexical = 2
            semantic = 0.8
        elif "平安银行" in query:
            selected = [record for record in records if "000001" in f"{record.title}\n{record.content}"]
            lexical = len(selected)
            semantic = 0.8
        elif "宁德时代" in query:
            selected = records[:1]
            lexical = 2
            semantic = 0.9
        else:
            selected = records[:1]
            lexical = 0
            semantic = 0.4
        return RetrievalResponse(
            status="available" if selected else "missing",
            query=query,
            hits=[RetrievalHit(
                news_id=record.news_id,
                title=record.title,
                original_url=record.original_url,
                source_id=record.source_id,
                feed_id=record.feed_id,
                published_at=record.published_at,
                score=0.03,
                semantic_score=semantic,
                lexical_score=3 if lexical else 0,
                recall_sources="vector+lexical" if lexical else "vector",
                excerpt=record.content,
                content_scope=record.content_scope,
                model_name="fixture-bge",
            ) for record in selected[:top_k]],
            manifest_hash="a" * 64,
            model_name="fixture-bge",
            retrieval_method="hybrid_rrf",
            lexical_hit_count=lexical,
            vector_candidate_count=len(selected),
            limitations=[],
        )


def build_agent(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    records = [
        make_news("a", "国家统计局：工业企业利润增长16.0%", "全国工业企业利润同比增长16.0%。"),
        make_news("b", "国家统计局：工业企业利润保持较快增长", "统计师解读工业企业利润同比增长16.0%。"),
        make_news("c", "我国加速推进人工智能+制造专项行动", "人工智能与制造融合专项行动启动。"),
        make_news("d", "国家统计局工业司于卫宁解读1—9月工业企业利润数据", "1—9月工业企业利润解读。"),
    ]
    for record in records:
        store.upsert(record)
    repository = EventRepository(store)
    events = FinSightEventService(repository, tmp_path)
    candidate = EventCandidate(
        candidate_id="candidate:" + "1" * 24,
        left_news_id=records[0].news_id,
        right_news_id=records[1].news_id,
        left_title=records[0].title,
        right_title=records[1].title,
        left_url=records[0].original_url,
        right_url=records[1].original_url,
        left_feed_id=records[0].feed_id,
        right_feed_id=records[1].feed_id,
        left_published_at=records[0].published_at,
        right_published_at=records[1].published_at,
        status="needs_review",
        semantic_score=0.9,
        title_similarity=0.8,
        time_distance_days=0,
        shared_terms=["工业"],
        entity_signal="same_model_entity",
        conflict_reasons=[],
        evidence=[],
        match_version="event-candidate-v1",
        detected_at=NOW,
    )
    repository.save_candidate(candidate)
    event_id = repository.review(
        candidate.candidate_id, "confirm", "工业企业利润数据发布", "macro_statistics_release",
        "tester", "两篇报道经复核属于同一统计发布。",
    )
    tools = AgentTools(store, FakeRetrieval(), events)
    agent = FinSightAgent(AgentRepository(store), tools, lambda: NOW)
    return agent, records, event_id


def test_planner_parses_relative_time_and_query():
    plan = AgentPlanner(NOW).plan("最近一周人工智能产业有哪些重要变化？")
    assert plan["intent"] == "general"
    assert plan["query"] == "人工智能"
    assert plan["start_at"] == NOW - timedelta(days=7)
    assert plan["end_at"] == NOW
    company_plan = AgentPlanner(NOW).plan("某某公司经营怎么样？")
    assert "某某公司" in company_plan["required_terms"]


def test_news_question_returns_real_source_claims(tmp_path):
    agent, records, _ = build_agent(tmp_path)
    response = agent.run(AgentAskRequest(
        question="最近一周人工智能产业有哪些重要变化？"
    ))
    assert response.status == "partial"
    assert len(response.claims) == 1
    assert response.claims[0].claim_type == "source_statement"
    assert response.evidence[0].evidence_id == f"{records[2].news_id}:article"
    assert [trace.tool for trace in response.tool_trace] == ["search_news"]


def test_event_question_combines_tools_without_duplicate_evidence(tmp_path):
    agent, records, event_id = build_agent(tmp_path)
    response = agent.run(AgentAskRequest(
        question="国家统计局工业企业利润有哪些相关事件？"
    ))
    assert response.status == "available"
    assert [trace.tool for trace in response.tool_trace] == ["search_news", "search_events", "get_event_detail"]
    ids = {item.evidence_id for item in response.evidence}
    assert len(ids) == len(response.evidence) == 3
    assert f"{event_id}:archive" in ids
    assert f"{records[3].news_id}:article" not in ids
    assert any(claim.claim_type == "fact" and "2 篇材料" in claim.text for claim in response.claims)


def test_event_detail_by_id_returns_real_timeline(tmp_path):
    agent, _, event_id = build_agent(tmp_path)
    response = agent.run(AgentAskRequest(question=f"查询事件 {event_id} 的时间线"))
    assert response.status == "available"
    assert [trace.tool for trace in response.tool_trace] == ["get_event_detail"]
    assert len(response.evidence) == 3
    assert "工业企业利润数据发布" in response.direct_answer


def test_low_score_semantic_neighbors_do_not_support_company_conclusion(tmp_path):
    agent, _, _ = build_agent(tmp_path)
    response = agent.run(AgentAskRequest(
        question="宁德时代近期经营怎么样？"
    ))
    assert response.status == "missing"
    assert response.claims == []
    assert response.evidence == []
    assert "没有找到相关新闻" in response.direct_answer
    assert response.unknowns


def test_watchlist_company_name_also_matches_its_stock_code(tmp_path):
    agent, _, _ = build_agent(tmp_path)
    bank_news = make_news(
        "bank-flow", "银行行业资金流向日报", "资金流向摘要只保留证券代码 000001，公司名称已被截断。"
    )
    agent.tools.news.upsert(bank_news)
    companies = CompanyRepository(agent.tools.news)
    companies.register("000001", "平安银行")
    agent.companies = companies
    response = agent.run(AgentAskRequest(question="平安银行近期经营怎么样？"))
    assert response.status == "partial"
    assert [item.title for item in response.evidence] == [bank_news.title]
    assert response.coverage.result_count == 1


def test_compare_news_returns_deterministic_differences(tmp_path):
    agent, records, _ = build_agent(tmp_path)
    response = agent.run(AgentAskRequest(
        question=f"对比 {records[0].news_id} 和 {records[1].news_id}"
    ))
    assert response.status == "available"
    assert len(response.evidence) == 2
    assert response.claims[0].rule_id == "comparison"
    assert "可展开两篇报道查看具体内容" in response.direct_answer
    assert [trace.tool for trace in response.tool_trace] == ["compare_news"]


def test_compare_requires_two_news_ids(tmp_path):
    agent, records, _ = build_agent(tmp_path)
    response = agent.run(AgentAskRequest(
        question=f"对比 {records[0].news_id}"
    ))
    assert response.status == "needs_input"
    assert response.tool_trace == []


def test_unknown_evidence_id_is_rejected():
    claim = AgentClaim(
        claim_id="claim:" + "1" * 24,
        claim_type="fact",
        text="伪造结论",
        evidence_ids=["news:does-not-exist"],
        support_status="supported",
        rule_id="database_count",
    )
    with pytest.raises(AgentError, match="未知 evidence_id"):
        FinSightAgent._validate([claim], [])


def test_agent_api_persists_session_and_tool_logs(tmp_path):
    agent, _, _ = build_agent(tmp_path)
    app = FastAPI()
    app.include_router(create_finsight_router(agent.tools.news, object(), agent=agent))
    client = TestClient(app)
    response = client.post("/api/finsight/agent/chat", json={"question": "国家统计局工业企业利润有哪些相关事件？"})
    assert response.status_code == 200
    session_id = response.json()["session_id"]
    session = client.get(f"/api/finsight/agent/sessions/{session_id}")
    assert session.status_code == 200
    logs = client.get(f"/api/finsight/agent/sessions/{session_id}/tools")
    assert logs.status_code == 200
    assert len(logs.json()) == 3
    assert client.get("/api/finsight/agent/sessions").status_code == 200


def test_tool_failure_returns_error_without_claims(tmp_path):
    agent, _, _ = build_agent(tmp_path)

    def fail(*args, **kwargs):
        raise AgentError("index_stale", "index_stale")

    agent.tools.retrieval.search = fail
    response = agent.run(AgentAskRequest(
        question="人工智能有哪些新闻？"
    ))
    assert response.status == "error"
    assert response.claims == []
    assert response.errors
    assert response.tool_trace[0].status == "error"
    assert "新闻索引需要更新" in response.direct_answer
    assert "仅重建新闻索引" in response.direct_answer
    assert "工具执行或证据校验失败" not in response.direct_answer
    assert agent.repository.get(response.session_id).status == "error"


def test_follow_up_inherits_company_time_and_parent_without_reusing_old_answer(tmp_path):
    agent, _, _ = build_agent(tmp_path)
    bank_news = make_news(
        "bank-follow-up", "平安银行发布经营公告", "平安银行公布经营变化与风险说明。"
    )
    agent.tools.news.upsert(bank_news)
    companies = CompanyRepository(agent.tools.news)
    companies.register("000001", "平安银行")
    agent.companies = companies

    first = agent.run(AgentAskRequest(question="平安银行最近一周经营怎么样？", top_k=3))
    second = agent.run(AgentAskRequest(
        question="那它的风险呢？", top_k=3, conversation_id=first.conversation_id
    ))

    assert first.conversation_id == second.conversation_id
    assert first.session_id != second.session_id
    assert second.parent_session_id == first.session_id
    assert "平安银行" in second.resolved_question
    assert second.query_rewrite.method == "rules"
    assert second.query_rewrite.inherit_time is True
    assert second.coverage.start_at == first.coverage.start_at
    assert second.coverage.scope.endswith("（继承上一轮）")
    assert second.conversation_context.active_stock_code == "000001"
    assert len(agent.repository.history(first.conversation_id)) == 2


def test_ordinal_follow_up_uses_previous_ordered_news_evidence(tmp_path):
    agent, records, _ = build_agent(tmp_path)
    first = agent.run(AgentAskRequest(
        question="国家统计局工业企业利润有哪些相关事件？", top_k=3
    ))
    second = agent.run(AgentAskRequest(
        question="对比刚才前两篇", conversation_id=first.conversation_id
    ))

    assert second.status == "available"
    assert second.query_rewrite.method == "rules"
    assert [trace.tool for trace in second.tool_trace] == ["compare_news"]
    assert {item.evidence_id for item in second.evidence} == {
        f"{records[0].news_id}:article", f"{records[1].news_id}:article"
    }


def test_ambiguous_follow_up_does_not_search_or_invent_context(tmp_path):
    agent, _, _ = build_agent(tmp_path)
    response = agent.run(AgentAskRequest(question="那它的风险呢？"))

    assert response.status == "needs_input"
    assert response.tool_trace == []
    assert response.evidence == []
    assert response.query_rewrite.status == "needs_clarification"
    assert response.conversation_id.startswith("conv:")


def test_conversation_api_replays_turns_in_chronological_order(tmp_path):
    agent, _, _ = build_agent(tmp_path)
    app = FastAPI()
    app.include_router(create_finsight_router(agent.tools.news, object(), agent=agent))
    client = TestClient(app)
    first = client.post(
        "/api/finsight/agent/chat", json={"question": "最近一周人工智能产业有哪些变化？"}
    ).json()
    client.post("/api/finsight/agent/chat", json={
        "question": "继续说刚才那个人工智能事件", "conversation_id": first["conversation_id"]
    })

    response = client.get(f"/api/finsight/agent/conversations/{first['conversation_id']}")
    assert response.status_code == 200
    turns = response.json()
    assert len(turns) == 2
    assert turns[0]["session_id"] == first["session_id"]
    assert turns[1]["parent_session_id"] == first["session_id"]
    assert turns[1]["resolved_question"]


def test_stale_snapshot_agent_uses_embedded_record_not_current_content(tmp_path):
    agent, records, _ = build_agent(tmp_path)
    original = next(record for record in records if "人工智能" in record.title)
    changed = original.model_copy(update={
        "title": "当前正文不应混入历史快照",
        "content": "更新后的当前正文",
        "content_hash": "f" * 64,
    })
    agent.tools.news.upsert(changed)

    class SnapshotRetrieval:
        def search(self, *args, **kwargs):
            return RetrievalResponse(
                status="available",
                query="人工智能",
                hits=[RetrievalHit(
                    news_id=original.news_id,
                    title=original.title,
                    original_url=original.original_url,
                    source_id=original.source_id,
                    feed_id=original.feed_id,
                    published_at=original.published_at,
                    score=0.03,
                    semantic_score=0.9,
                    lexical_score=3,
                    recall_sources="vector+lexical",
                    excerpt=original.content,
                    content_scope=original.content_scope,
                    model_name="fixture-bge",
                    snapshot_record=original,
                )],
                manifest_hash="b" * 64,
                model_name="fixture-bge",
                retrieval_method="hybrid_rrf",
                lexical_hit_count=1,
                vector_candidate_count=1,
                snapshot_current=False,
                snapshot_created_at=NOW,
                limitations=[],
            )

    agent.tools.retrieval = SnapshotRetrieval()
    response = agent.run(AgentAskRequest(question="人工智能有哪些新闻？"))
    assert response.status == "partial"
    assert response.coverage.index_current is False
    assert response.coverage.index_manifest_hash == "b" * 64
    assert response.evidence[0].text == f"{original.title}\n{original.content}"
    assert "当前正文不应混入历史快照" not in response.evidence[0].text
    assert "已保存新闻快照" in response.direct_answer


def test_legacy_stale_snapshot_never_falls_back_to_current_record(tmp_path):
    agent, records, _ = build_agent(tmp_path)
    original = records[0]

    class LegacySnapshotRetrieval:
        def search(self, *args, **kwargs):
            return RetrievalResponse(
                status="available",
                query="人工智能",
                hits=[RetrievalHit(
                    news_id=original.news_id,
                    title=original.title,
                    original_url=original.original_url,
                    source_id=original.source_id,
                    feed_id=original.feed_id,
                    published_at=original.published_at,
                    score=0.03,
                    semantic_score=0.9,
                    lexical_score=3,
                    recall_sources="vector+lexical",
                    excerpt=original.content,
                    content_scope=original.content_scope,
                    model_name="fixture-bge",
                )],
                manifest_hash="b" * 64,
                model_name="fixture-bge",
                retrieval_method="hybrid_rrf",
                lexical_hit_count=1,
                vector_candidate_count=1,
                snapshot_current=False,
                limitations=[],
            )

    agent.tools.retrieval = LegacySnapshotRetrieval()
    response = agent.run(AgentAskRequest(question="人工智能有哪些新闻？"))
    assert response.status == "error"
    assert response.claims == []
    assert response.evidence == []
    assert "快照内嵌证据" in response.direct_answer


def test_agent_replenishes_slots_taken_by_duplicate_titles(tmp_path):
    agent, records, _ = build_agent(tmp_path)
    duplicate = make_news("ai-duplicate", records[2].title, "同一标题的另一来源摘要。")
    distinct = make_news("ai-distinct", "人工智能产业另一项真实进展", "另一项人工智能产业进展。")
    agent.tools.news.upsert(duplicate)
    agent.tools.news.upsert(distinct)
    response = agent.run(AgentAskRequest(question="人工智能有哪些新闻？", top_k=2))
    assert response.status == "partial"
    assert response.errors == []
    assert response.tool_trace[0].arguments["top_k"] == 6
    assert len(response.evidence) == 2
    assert len({item.title for item in response.evidence}) == 2
    assert any(item.title == distinct.title for item in response.evidence)
