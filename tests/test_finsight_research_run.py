from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.analysis import FinSightAnalysisService
from app.finsight.company_store import CompanyRepository
from app.finsight.models import CompanyCollectionBatch, ResearchRunRequest
from app.finsight.research_board import FinSightResearchBoardService
from app.finsight.research_run import ResearchRunService
from app.finsight.research_run_store import ResearchRunRepository
from app.finsight.router import create_finsight_router
from app.finsight.stock_news import parse_stock_news_item
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def make_news(code="300750", name="宁德时代"):
    return parse_stock_news_item({
        "新闻标题": f"{name}完成新合作备案",
        "新闻内容": f"{name}完成新合作备案。",
        "发布时间": "2026-12-09 09:30:00",
        "文章来源": "证券时报",
        "新闻链接": f"https://finance.eastmoney.com/a/{code}.html",
    }, code, NOW)


def collection_batch(status="available", errors=None):
    return CompanyCollectionBatch(
        batch_id="batch:test",
        status=status,
        started_at=NOW,
        finished_at=NOW,
        company_count=1,
        succeeded_count=1 if status != "error" else 0,
        failed_count=0 if status != "error" else 1,
        inserted_count=1,
        unchanged_count=0,
        updated_count=0,
        runs=[],
        errors=errors or [],
        limitations=[],
    )


def fake_steps(step):
    if step.name == "analysis":
        return {
            "runs": [],
            "stopped_early": False,
            "analysis_stats": {
                "fully_analyzed_news_count": 1,
                "news_total": 1,
                "unanalyzed_news_count": 0,
                "partially_analyzed_news_count": 0,
            },
        }
    if step.name == "index":
        return {"status": {"n_documents": 1, "current": True}}
    raise AssertionError("统一研究不应执行主题或事件维护")


def build_service(tmp_path, scheduler=None, collector=None, step_runner=None, recover=False, analyzer=None):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    board = FinSightResearchBoardService(store, companies)

    def default_collector(code, _limit):
        item = make_news(code, companies.get(code).display_name)
        store.upsert(item)
        companies.associate(companies.get(code), item, NOW)
        return collection_batch()

    service = ResearchRunService(
        store,
        companies,
        board,
        collector or default_collector,
        step_runner=step_runner or fake_steps,
        scheduler=scheduler or (lambda target: target()),
        recover_interrupted=recover,
        analysis_service=FinSightAnalysisService(store, analyzer) if analyzer is not None else None,
    )
    return service, store, companies


def request():
    return ResearchRunRequest(
        stock_code="300750",
        company_name="宁德时代",
        question="这家公司近期怎么样？",
    )


def test_research_run_creates_company_and_executes_only_required_stages(tmp_path):
    service, _, companies = build_service(tmp_path)
    released = []
    result = service.start(request(), after_release=lambda: released.append(True))
    assert result.status == "available"
    assert result.current_stage == "finished"
    assert result.board is not None
    assert result.board.coverage["direct_material_count"] == 1
    assert [step.name for step in result.steps] == ["collection", "analysis", "index", "research"]
    assert companies.get("300750").display_name == "宁德时代"
    assert service.get(result.run_id).board_id == result.board_id
    assert released == [True]


def test_research_run_degrades_but_never_invents_missing_analysis(tmp_path):
    service, store, companies = build_service(tmp_path)
    company = companies.register("300750", "宁德时代")
    item = make_news()
    store.upsert(item)
    companies.associate(company, item, NOW)

    def failed_collection(*args):
        raise RuntimeError("upstream unavailable")

    def failed_steps(step):
        if step.name == "analysis":
            raise RuntimeError("model unavailable")
        return {"status": {"n_documents": 1, "current": False}}

    service.collector = failed_collection
    service.step_runner = failed_steps
    result = service.start(request())
    assert result.status == "partial"
    assert result.board is not None
    assert [step.status for step in result.steps[:3]] == ["partial", "partial", "partial"]
    assert "collection:RuntimeError" in result.errors
    assert "analysis:RuntimeError" in result.errors
    assert any("检查模型服务" in item for item in result.limitations)
    assert all("unavailable" not in item for item in result.limitations)


def test_research_run_research_failure_is_persisted_without_sensitive_exception_text(tmp_path):
    service, _, _ = build_service(tmp_path)

    def fail_board(_request):
        raise RuntimeError("private local path must not be returned")

    service.board_service.generate = fail_board
    result = service.start(request())
    assert result.status == "error"
    assert result.board is None
    assert result.steps[-1].status == "error"
    assert result.errors[-1] == "research:RuntimeError"
    assert "private local path" not in result.model_dump_json()


def test_unfinished_run_is_interrupted_on_service_recovery(tmp_path):
    service, store, companies = build_service(tmp_path, scheduler=lambda _target: None)
    queued = service.start(request())
    assert queued.status == "queued"
    recovered = ResearchRunService(
        store,
        companies,
        service.board_service,
        service.collector,
        step_runner=fake_steps,
        recover_interrupted=True,
    )
    restored = recovered.get(queued.run_id)
    assert restored.status == "interrupted"
    assert restored.current_stage == "finished"
    assert "service_restarted" in restored.errors


def test_research_run_api_polls_result_and_rejects_concurrent_run(tmp_path):
    scheduled = []
    service, store, _ = build_service(tmp_path, scheduler=scheduled.append)
    app = FastAPI()
    app.include_router(create_finsight_router(
        store,
        object(),
        research_runs=service,
    ))
    client = TestClient(app)
    response = client.post("/api/finsight/research/runs", json=request().model_dump(mode="json"))
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    assert response.json()["status"] == "queued"
    assert client.post("/api/finsight/research/runs", json=request().model_dump(mode="json")).status_code == 409
    assert len(scheduled) == 1
    scheduled.pop(0)()
    completed = client.get(f"/api/finsight/research/runs/{run_id}")
    assert completed.status_code == 200
    assert completed.json()["status"] == "available"
    assert completed.json()["board"]["company"]["stock_code"] == "300750"


class TitleAnalyzer:
    def __init__(self):
        self.calls = []

    def infer(self, task, text, event_type="无"):
        self.calls.append((task, text, event_type))
        return {
            "status": "completed", "task": task, "answer": "积极",
            "decision": "auto", "decision_reason": "fixture", "schema_valid": True,
            "request_id": f"title-{len(self.calls)}", "flags": [],
        }


def test_research_run_analyzes_only_selected_news_titles(tmp_path):
    analyzer = TitleAnalyzer()
    service, store, _ = build_service(tmp_path, analyzer=analyzer)
    result = service.start(request())
    assert result.status == "available"
    assert analyzer.calls == [("emotion", "宁德时代完成新合作备案", "无")]
    assert "标题情绪：1/1 条已完成" in result.steps[1].summary
    current = store.current_analysis("emotion")
    assert len(current) == 1
    assert current[0].input_scope == "title"
    assert any(item.kind == "news_analysis" for item in result.board.evidence)


def test_router_recovers_unfinished_runs_only_when_application_starts(tmp_path):
    service, _, _ = build_service(tmp_path, scheduler=lambda _target: None)
    queued = service.start(request())
    app = FastAPI()
    app.include_router(create_finsight_router(
        store=service.repository.store,
        fetcher=object(),
        research_runs=service,
        recover_interrupted_on_startup=True,
    ))
    assert service.get(queued.run_id).status == "queued"
    with TestClient(app):
        recovered = service.get(queued.run_id)
        assert recovered.status == "interrupted"
        assert "service_restarted" in recovered.errors
