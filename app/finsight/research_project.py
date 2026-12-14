import hashlib
from uuid import uuid4

from app.finsight.artifact import build_artifact_html
from app.finsight.artifact_store import ResearchArtifactRepository
from app.finsight.models import (
    ResearchAnnotation,
    ResearchAnnotationRequest,
    ResearchArtifactResponse,
    ResearchArtifactSummary,
    ResearchProjectResponse,
    ResearchProjectSummary,
)
from app.schemas import utc_now


class ResearchProjectService:
    def __init__(self, store, run_service, board_service, agent_repository):
        self.run_service = run_service
        self.board_service = board_service
        self.agent_repository = agent_repository
        self.artifacts = ResearchArtifactRepository(store)

    def list(self, limit=20) -> list[ResearchProjectSummary]:
        projects = []
        for run in self.run_service.repository.list(limit=limit):
            board = run.board
            projects.append(ResearchProjectSummary(
                project_id=run.run_id,
                stock_code=run.request.stock_code,
                company_name=(
                    board.company.display_name if board
                    else f"政策追踪 · {run.policy_result.topic}" if run.policy_result
                    else run.request.company_name or run.request.stock_code
                ),
                question=run.request.question,
                status=run.status,
                board_id=run.board_id,
                material_count=(
                    board.coverage.get("direct_material_count", 0) if board
                    else len(run.policy_result.evidence) if run.policy_result else 0
                ),
                created_at=run.created_at,
                updated_at=run.finished_at or run.created_at,
                artifact_count=len(self.artifacts.list(run.run_id)),
            ))
        return projects

    def get(self, run_id: str) -> ResearchProjectResponse:
        run = self.run_service.get(run_id)
        if run is None:
            raise KeyError(run_id)
        conversations = self.agent_repository.list(limit=1000)
        conversation_ids = sorted({
            response.conversation_id
            for response in conversations
            if response.research_run_id == run_id and response.conversation_id
        })
        return ResearchProjectResponse(
            project=run,
            boards=self.board_service.list(run.request.stock_code) if run.request.stock_code else [],
            artifacts=self.artifacts.list(run_id),
            conversation_ids=conversation_ids,
            limitations=[
                "项目直接复用持久化研究任务，不复制新闻、快照或对话事实。",
                "关联对话只按 research_run_id 归集，不按公司名称猜测。",
            ],
        )

    def _artifact_response(self, artifact_id: str) -> ResearchArtifactResponse:
        stored = self.artifacts.get(artifact_id)
        if stored is None:
            raise KeyError(artifact_id)
        artifact, _ = stored
        run = self.run_service.get(artifact.run_id)
        if run is None:
            raise KeyError(artifact.run_id)
        return ResearchArtifactResponse(
            artifact=artifact,
            run=run,
            annotations=self.artifacts.annotations(artifact_id),
            limitations=[
                "Artifact 是不可变证据视图，不更新为最新新闻，也不证明来源陈述为真。",
                "HTML 无脚本；原始证据不被批注覆盖，批注按独立记录保存。",
                "仅包含已有来源片段与元数据，不新增全文转载或公网分享权限。",
            ],
        )

    def create_artifact(self, run_id: str, title=None) -> ResearchArtifactResponse:
        run = self.run_service.get(run_id)
        if run is None:
            raise KeyError(run_id)
        if run.board is None and run.policy_result is None:
            raise ValueError("研究任务尚未生成简报，不能创建 Artifact")
        manifest_identity = (
            run.board.input_manifest_hash if run.board
            else run.policy_result.manifest_hash
        )
        artifact_id = "artifact:" + hashlib.sha256(
            f"{run_id}|{manifest_identity}".encode("utf-8")
        ).hexdigest()[:24]
        html_content = build_artifact_html(run)
        default_title = (
            f"{run.board.company.display_name} · 证据研究简报" if run.board
            else f"政策追踪 · {run.policy_result.topic}"
        )
        summary = ResearchArtifactSummary(
            artifact_id=artifact_id,
            run_id=run_id,
            title=title or default_title,
            created_at=utc_now(),
            manifest_hash=hashlib.sha256(html_content.encode("utf-8")).hexdigest(),
        )
        self.artifacts.save(summary, html_content)
        return self._artifact_response(artifact_id)

    def get_artifact(self, artifact_id: str) -> ResearchArtifactResponse:
        return self._artifact_response(artifact_id)

    def export_artifact(self, artifact_id: str) -> tuple[ResearchArtifactSummary, str]:
        stored = self.artifacts.get(artifact_id)
        if stored is None:
            raise KeyError(artifact_id)
        artifact, html_content = stored
        if hashlib.sha256(html_content.encode("utf-8")).hexdigest() != artifact.manifest_hash:
            raise ValueError("Artifact 内容校验失败，禁止导出被修改版本")
        return artifact, html_content

    def annotate(self, artifact_id: str, request: ResearchAnnotationRequest) -> ResearchArtifactResponse:
        if self.artifacts.get(artifact_id) is None:
            raise KeyError(artifact_id)
        self.artifacts.add_annotation(ResearchAnnotation(
            annotation_id=f"note:{uuid4().hex[:24]}",
            artifact_id=artifact_id,
            author=request.author,
            text=request.text,
            created_at=utc_now(),
        ))
        return self._artifact_response(artifact_id)
