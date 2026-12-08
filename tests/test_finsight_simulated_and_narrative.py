import json
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.company_store import CompanyRepository
from app.finsight.evaluation_service import FinSightEvaluationService
from app.finsight.evaluation_store import EvaluationRepository
from app.finsight.models import AnalysisResult
from app.finsight.simulated_evaluation import SimulatedEvaluationService
from app.finsight.stock_news import parse_stock_news_item
from app.finsight.store import SQLiteFinSightStore
from app.finsight.router import create_finsight_router
from app.schemas import EvidenceItem
from app.services.narrative import DeepSeekNarrativeGenerator, narrative_from_settings
from app.services.deduplication import content_fingerprint
from app.config import Settings


NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def evidence():
    return EvidenceItem(
        evidence_id="news:1:article",
        kind="news_article",
        company_id="cn_share:300750",
        source="证券时报",
        source_locator="https://finance.eastmoney.com/a/1.html",
        title="宁德时代增长",
        text="宁德时代增长",
        url="https://finance.eastmoney.com/a/1.html",
        published_at=NOW,
        value={"content_rights": "excerpt_only", "content_scope": "excerpt"},
    )


def payload(claims):
    return {
        "choices": [{"message": {"content": json.dumps({"claims": claims}, ensure_ascii=False)}}]
    }


def valid_claim():
    return {
        "subject": "宁德时代",
        "predicate": "source_growth",
        "value": "宁德时代增长",
        "evidence_id": "news:1:article",
        "quote_start": 0,
        "quote_end": 6,
    }


def test_deepseek_is_disabled_by_default_and_never_calls_network():
    transport = httpx.MockTransport(lambda request: (_ for _ in ()).throw(AssertionError("不应调用网络")))
    result = DeepSeekNarrativeGenerator(transport=transport).generate("研究宁德时代", [evidence()])
    assert result.generator == "deterministic_v1"
    assert result.fallback_reason == "external_llm_disabled"
    assert result.claims == []


def test_deepseek_candidates_are_accepted_only_with_exact_evidence_quote():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=payload([valid_claim()]))

    result = DeepSeekNarrativeGenerator(
        enabled=True,
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    ).generate("研究宁德时代", [evidence()])
    assert result.generator == "deepseek-4.1-flash"
    assert len(result.claims) == 1
    assert result.claims[0].support_status.value == "supported"
    assert result.claims[0].value == "宁德时代增长"
    assert seen[0].url.path == "/chat/completions"
    assert json.loads(seen[0].content)["model"] == "deepseek-4.1-flash"


def test_deepseek_fake_evidence_or_bad_quote_falls_back_without_claims():
    for candidate in [
        {**valid_claim(), "evidence_id": "news:fake"},
        {**valid_claim(), "quote_end": 5},
    ]:
        result = DeepSeekNarrativeGenerator(
            enabled=True,
            api_key="test-key",
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload([candidate]))),
        ).generate("研究宁德时代", [evidence()])
        assert result.generator == "deterministic_v1"
        assert result.claims == []
        assert result.fallback_reason.startswith("external_llm_validation_failed")


def test_deepseek_failure_and_budget_have_deterministic_fallback():
    failing = DeepSeekNarrativeGenerator(
        enabled=True,
        api_key="test-key",
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
    )
    result = failing.generate("研究宁德时代", [evidence()])
    assert result.fallback_reason.startswith("external_llm_validation_failed")
    assert failing.generate("再次研究", [evidence()]).fallback_reason == "external_llm_budget_exceeded"


def test_settings_default_to_deepseek_flash_without_enabling_external_calls():
    generator = narrative_from_settings(Settings())
    assert generator.model == "deepseek-4.1-flash"
    assert generator.enabled is False
    assert generator.max_calls == 1


def make_news(content="宁德时代营收增长。"):
    return parse_stock_news_item({
        "新闻标题": content,
        "新闻内容": content,
        "发布时间": "2026-12-08 09:30:00",
        "文章来源": "证券时报",
        "新闻链接": "http://finance.eastmoney.com/a/simulated.html",
    }, "300750", NOW)


def save_model(news, answer="消极"):
    return AnalysisResult(
        analysis_id="a" * 32,
        news_id=news.news_id,
        task="emotion",
        status="completed",
        answer=answer,
        decision="auto",
        request_id="r" * 32,
        raw_response={},
        input_hash=news.content_hash,
        retrieved_at=NOW,
    )


def test_simulated_reviews_do_not_change_human_metrics_and_find_disagreements(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    news = make_news()
    store.upsert(news)
    store.save_analysis(save_model(news))
    companies.associate(company, news, NOW)
    repository = EvaluationRepository(tmp_path / "evaluation.db")
    service = SimulatedEvaluationService(store, repository, companies)
    report = service.run()
    assert report.record_count == 1
    assert report.disagreement_count >= 1
    assert report.human_metrics_affected is False
    assert repository.current_map() == {}
    human = FinSightEvaluationService(store, repository)
    assert human.metrics().evaluation_status == "unlabeled"
    assert human.metrics().emotion["macro_f1"] is None


def test_simulated_api_separates_simulated_and_human_reports(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    news = make_news()
    store.upsert(news)
    store.save_analysis(save_model(news))
    companies.associate(company, news, NOW)
    repository = EvaluationRepository(tmp_path / "evaluation.db")
    evaluation = FinSightEvaluationService(store, repository)
    app = FastAPI()
    app.include_router(create_finsight_router(
        store, object(), companies=companies, evaluation=evaluation,
    ))
    client = TestClient(app)
    response = client.post("/api/finsight/evaluation/simulated/run", json={"limit": 1})
    assert response.status_code == 200
    assert response.json()["record_count"] == 1
    assert client.get("/api/finsight/evaluation/simulated/report").json()["generator"] == "simulated_rules_v1"
    assert client.get("/api/finsight/evaluation/metrics").json()["evaluation_status"] == "unlabeled"


def test_simulated_stratified_selection_covers_sources_and_is_idempotent(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    repository = EvaluationRepository(tmp_path / "evaluation.db")
    service = SimulatedEvaluationService(store, repository, companies)
    for index, feed_id in enumerate(["feed_a", "feed_a", "feed_b", "feed_b"]):
        news = make_news()
        content = f"宁德时代营收增长 {'长' * (300 * index)}"
        news = news.model_copy(update={
            "news_id": f"news:{index + 1:024x}",
            "title": f"标题{index}",
            "content": content,
            "content_hash": content_fingerprint(content),
            "feed_id": feed_id,
            "canonical_url": f"http://finance.eastmoney.com/a/{feed_id}-{index}.html",
            "original_url": f"http://finance.eastmoney.com/a/{feed_id}-{index}.html",
        })
        store.upsert(news)
        companies.associate(company, news, NOW)
    report = service.run(limit=3, strategy="stratified")
    records = service.repository.list()
    assert report.record_count == 3
    assert report.selection_strategy == "stratified"
    assert len({record.news_id for record in records}) == 3
    feed_ids = {store.get(record.news_id).feed_id for record in records}
    assert feed_ids == {"feed_a", "feed_b"}
    service.run(limit=3, strategy="stratified")
    assert service.report().record_count == 3
