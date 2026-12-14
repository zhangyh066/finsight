import json
import socket
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone

import uvicorn
from fastapi import FastAPI

from app.finsight.agent import FinSightAgent
from app.finsight.agent_store import AgentRepository
from app.finsight.agent_tools import AgentTools
from app.finsight.company_store import CompanyRepository
from app.finsight.event_store import EventRepository
from app.finsight.events import FinSightEventService
from app.finsight.models import (
    AgentAskRequest,
    CompanyCollectionBatch,
    ResearchAnnotationRequest,
    ResearchRunRequest,
    RetrievalHit,
    RetrievalResponse,
)
from app.finsight.research_board import FinSightResearchBoardService
from app.finsight.research_project import ResearchProjectService
from app.finsight.research_run import ResearchRunService
from app.finsight.router import create_finsight_router
from app.finsight.stock_news import parse_stock_news_item
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc)


@contextmanager
def live_app(app):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="error", access_log=False,
    ))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        if not server.started:
            raise RuntimeError("测试 HTTP 服务未能启动")
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def request_json(url, payload=None):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"},
        method="POST" if payload is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def prepare(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    board = FinSightResearchBoardService(store, companies)
    record = parse_stock_news_item({
        "新闻标题": "宁德时代完成新合作备案",
        "新闻内容": "宁德时代完成新合作备案。",
        "发布时间": "2026-12-09 09:30:00",
        "文章来源": "证券时报",
        "新闻链接": "https://finance.eastmoney.com/a/project.html",
    }, "300750", NOW)

    def collector(code, _limit):
        store.upsert(record)
        companies.associate(companies.get(code), record, NOW)
        return CompanyCollectionBatch(
            batch_id="batch:project",
            status="available",
            started_at=NOW,
            finished_at=NOW,
            company_count=1,
            succeeded_count=1,
            failed_count=0,
            inserted_count=1,
            unchanged_count=0,
            updated_count=0,
            runs=[],
            errors=[],
            limitations=[],
        )

    def steps(step):
        if step.name == "analysis":
            return {
                "runs": [], "stopped_early": False,
                "analysis_stats": {
                    "fully_analyzed_news_count": 1, "news_total": 1,
                    "unanalyzed_news_count": 0, "partially_analyzed_news_count": 0,
                },
            }
        return {"status": {"n_documents": 1, "current": True}}

    runs = ResearchRunService(
        store, companies, board, collector,
        step_runner=steps, scheduler=lambda target: target(),
    )
    run = runs.start(ResearchRunRequest(
        stock_code="300750", company_name="宁德时代", question="宁德时代近期经营怎么样？",
    ))

    class Retrieval:
        def search(self, *_args, **_kwargs):
            return RetrievalResponse(
                status="available",
                query="宁德时代",
                hits=[RetrievalHit(
                    news_id=record.news_id,
                    title=record.title,
                    original_url=record.original_url,
                    source_id=record.source_id,
                    feed_id=record.feed_id,
                    published_at=record.published_at,
                    score=0.03,
                    semantic_score=0.9,
                    lexical_score=3,
                    recall_sources="vector+lexical",
                    excerpt=record.content,
                    content_scope=record.content_scope,
                    model_name="fixture",
                    snapshot_record=record,
                )],
                manifest_hash="a" * 64,
                model_name="fixture",
                retrieval_method="hybrid_rrf",
                lexical_hit_count=1,
                vector_candidate_count=1,
                snapshot_current=True,
                limitations=[],
            )

    repository = AgentRepository(store)
    events = FinSightEventService(EventRepository(store), tmp_path)
    agent = FinSightAgent(repository, AgentTools(store, Retrieval(), events), lambda: NOW, companies=companies)
    projects = ResearchProjectService(store, runs, board, repository)
    return store, runs, run, agent, projects, record


def test_project_artifact_is_idempotent_exportable_and_annotations_are_separate(tmp_path):
    store, _, run, _, projects, _ = prepare(tmp_path)
    first = projects.create_artifact(run.run_id)
    second = projects.create_artifact(run.run_id)
    assert first.artifact.artifact_id == second.artifact.artifact_id
    artifact, html = projects.export_artifact(first.artifact.artifact_id)
    assert artifact.manifest_hash == first.artifact.manifest_hash
    assert "宁德时代" in html
    assert "<script" not in html
    original_html = html
    original_board = run.board.model_dump_json()
    annotated = projects.annotate(
        first.artifact.artifact_id,
        ResearchAnnotationRequest(author="human_reviewer_a", text="这是独立人工批注，不修改原始证据。"),
    )
    assert annotated.artifact.annotation_count == 1
    assert annotated.annotations[0].author == "human_reviewer_a"
    assert projects.export_artifact(first.artifact.artifact_id)[1] == original_html
    assert run.board.model_dump_json() == original_board

    summary = projects.list()[0]
    assert summary.project_id == run.run_id
    assert summary.artifact_count == 1
    assert summary.material_count == 1


def test_artifact_export_rejects_tampered_html(tmp_path):
    store, _, run, _, projects, _ = prepare(tmp_path)
    artifact = projects.create_artifact(run.run_id).artifact
    with store._connection() as connection:
        connection.execute(
            "UPDATE research_artifacts SET html_content=? WHERE artifact_id=?",
            ("<script>alert(1)</script>", artifact.artifact_id),
        )
    try:
        projects.export_artifact(artifact.artifact_id)
        raise AssertionError("篡改后的 Artifact 不应允许导出")
    except ValueError as error:
        assert "校验失败" in str(error)


def test_project_collects_only_linked_conversations_and_preserves_run_on_followup(tmp_path):
    _, _, run, agent, projects, _ = prepare(tmp_path)
    first = agent.run(AgentAskRequest(
        question="宁德时代近期经营怎么样？", research_run_id=run.run_id,
    ))
    assert first.research_run_id == run.run_id
    assert first.conversation_context.research_run_id == run.run_id
    followup = agent.run(AgentAskRequest(
        question="那它的风险呢？", conversation_id=first.conversation_id,
    ))
    assert followup.research_run_id == run.run_id
    project = projects.get(run.run_id)
    assert project.conversation_ids == [first.conversation_id]
    assert project.project.board_id == run.board_id
    assert len(project.boards) == 1


def test_project_artifact_api_export_has_safe_html_and_annotation_boundary(tmp_path):
    store, runs, run, agent, _, _ = prepare(tmp_path)
    app = FastAPI()
    app.include_router(create_finsight_router(
        store, object(), agent=agent, research_runs=runs,
    ))
    with live_app(app) as base:
        status, _, body = request_json(
            f"{base}/api/finsight/research/projects/{run.run_id}/artifact", {}
        )
        assert status == 200
        artifact_id = json.loads(body)["artifact"]["artifact_id"]
        artifact_path = f"artifact%3A{artifact_id.split(':', 1)[1]}"
        status, _, body = request_json(f"{base}/api/finsight/research/artifacts/{artifact_id}")
        assert status == 200, body
        status, headers, body = request_json(f"{base}/api/finsight/research/artifacts/{artifact_path}/export")
        assert status == 200, body
        assert "default-src 'none'" in headers["content-security-policy"]
        assert b"<script" not in body
        status, _, body = request_json(
            f"{base}/api/finsight/research/artifacts/{artifact_path}/annotations",
            {"author": "human_reviewer_a", "text": "独立批注"},
        )
        assert status == 200
        assert json.loads(body)["artifact"]["annotation_count"] == 1
        status, _, body = request_json(f"{base}/api/finsight/research/projects")
        assert status == 200
        assert json.loads(body)[0]["artifact_count"] == 1
