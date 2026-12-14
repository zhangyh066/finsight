import logging
import threading
from uuid import uuid4

from app.finsight.maintenance import CORE_STEPS, run_script
from app.finsight.models import (
    ResearchBoardRequest,
    ResearchRunRequest,
    ResearchRunResponse,
    ResearchRunStep,
)
from app.finsight.playbooks import ResearchPlaybookPlanner
from app.finsight.policy_research import PolicyResearchService
from app.finsight.research_run_store import ResearchRunRepository
from app.schemas import utc_now


logger = logging.getLogger(__name__)


class StageDegraded(RuntimeError):
    def __init__(self, summary, limitations, codes):
        super().__init__(summary)
        self.summary = summary
        self.limitations = limitations
        self.codes = codes


class ResearchRunService:
    def __init__(
        self,
        store,
        companies,
        board_service,
        collector,
        step_runner=None,
        scheduler=None,
        recover_interrupted=False,
        disclosure_collector=None,
        planner=None,
        policy_service=None,
        entity_aliases=None,
        channel_collector=None,
        channels=(),
        analysis_service=None,
    ):
        self.companies = companies
        self.board_service = board_service
        self.collector = collector
        self.analysis_service = analysis_service
        self.disclosure_collector = disclosure_collector
        self.channel_collector = channel_collector
        self.channels = tuple(channels)
        self.planner = planner or ResearchPlaybookPlanner(entity_aliases=entity_aliases)
        self.policy_service = policy_service or PolicyResearchService(store)
        self.step_runner = step_runner or run_script
        self.repository = ResearchRunRepository(store)
        self.scheduler = scheduler or self._start_thread
        if recover_interrupted:
            self.recover_interrupted()

    def recover_interrupted(self):
        self.repository.interrupt_unfinished()

    @staticmethod
    def _start_thread(target):
        thread = threading.Thread(target=target, name="finsight-research-run", daemon=True)
        thread.start()

    def start(self, request: ResearchRunRequest, after_release=None) -> ResearchRunResponse:
        decision = self.planner.plan(request)
        request = decision.request
        run = self.repository.save(ResearchRunResponse(
            run_id=f"research_run:{uuid4().hex}",
            request=request,
            status="queued",
            current_stage="queued",
            playbook=request.playbook,
            planning_method=decision.method,
            planning_reason=decision.reason,
            created_at=utc_now(),
        ))

        def execute():
            self._execute(run.run_id, after_release)

        try:
            self.scheduler(execute)
        except Exception as exc:
            logger.exception("Unable to schedule research run")
            run = self.repository.save(run.model_copy(update={
                "status": "error",
                "current_stage": "finished",
                "finished_at": utc_now(),
                "errors": [f"scheduler:{type(exc).__name__}"],
                "limitations": ["研究任务无法启动，请重试；已有材料不会受影响。"],
            }))
            if after_release:
                after_release()
        return self.repository.get(run.run_id)

    def get(self, run_id: str) -> ResearchRunResponse | None:
        return self.repository.get(run_id)

    def _update(self, run_id: str, **changes) -> ResearchRunResponse:
        run = self.repository.get(run_id)
        if run is None:
            raise KeyError(run_id)
        return self.repository.save(run.model_copy(update=changes))

    def _collect(self, request: ResearchRunRequest):
        if request.playbook == "policy_tracking":
            return "政策追踪使用当前官方材料库，不按企业采集或生成替代政策材料。", []
        company = self.companies.get(request.stock_code)
        if company is None:
            company = self.companies.register(
                request.stock_code, request.company_name or request.stock_code
            )
        summaries = []
        warnings = []
        errors = []
        try:
            result = self.collector(request.stock_code, request.collect_limit)
            summaries.append(
                f"个股新闻：新增 {result.inserted_count} 份，已有 {result.unchanged_count} 份，"
                f"更新 {result.updated_count} 份。"
            )
            if result.status == "error":
                errors.append("collection:CompanyCollectionError")
                warnings.append("个股新闻采集失败，本次继续使用公告和此前保存的材料。")
            elif result.status == "partial" or result.errors:
                warnings.append("部分个股新闻采集失败，本次继续使用已成功取得和此前保存的材料。")
        except Exception as exc:
            errors.append(f"collection:{type(exc).__name__}")
            warnings.append("个股新闻采集异常，本次继续使用公告和此前保存的材料。")

        if self.disclosure_collector is not None:
            try:
                result = self.disclosure_collector(
                    request.stock_code, min(request.collect_limit, 20)
                )
                summaries.append(
                    f"巨潮公告：新增 {result.inserted_count} 份，已有 {result.unchanged_count} 份，"
                    f"更新 {result.updated_count} 份。"
                )
                if result.status == "error":
                    errors.append("collection:DisclosureCollectionError")
                    warnings.append("巨潮公告采集失败，本次继续使用个股新闻和此前保存的材料。")
                elif result.status == "partial" or result.errors:
                    warnings.append("部分公告仅有元数据或采集失败，正文覆盖按实际情况展示。")
            except Exception as exc:
                errors.append(f"collection:{type(exc).__name__}")
                warnings.append("巨潮公告采集异常，本次继续使用个股新闻和此前保存的材料。")

        if self.channel_collector is not None:
            from app.finsight.akshare_feeds import FEED_BY_ID

            for feed_id in self.channels:
                source = FEED_BY_ID[feed_id].source
                try:
                    result = self.channel_collector(
                        feed_id, min(request.collect_limit, source.max_items, 20), company=company
                    )
                    summaries.append(
                        f"{source.name}：新增 {result.inserted_count} 份，已有 {result.unchanged_count} 份。"
                    )
                    if result.status == "error":
                        errors.append(f"collection:{feed_id}")
                        warnings.append(f"{source.name}采集失败，本次继续使用其他来源和已有材料。")
                    elif result.status == "partial" or result.errors:
                        warnings.append(f"{source.name}部分材料采集失败，已保留成功记录。")
                except Exception as exc:
                    errors.append(f"collection:{feed_id}:{type(exc).__name__}")
                    warnings.append(f"{source.name}采集异常，本次继续使用其他来源和已有材料。")

        summary = " ".join(summaries) or "本次没有取得新增材料，将检查此前保存的真实材料。"
        if errors:
            raise StageDegraded(summary, warnings, errors)
        return summary, warnings

    def _board_request(self, request: ResearchRunRequest) -> ResearchBoardRequest:
        return ResearchBoardRequest(**request.model_dump(
            exclude={"company_name", "collect_limit", "playbook", "policy_topic", "period_before", "period_after"}
        ))

    def _analyze(self, request):
        if self.analysis_service is not None:
            if request.playbook == "policy_tracking":
                return "政策追踪使用已保存的官方材料。", []
            ids = self.board_service.selected_news_ids(self._board_request(request))
            result = self.analysis_service.run(
                news_ids=ids, limit=request.limit, tasks=("emotion",), input_mode="title",
            )
            summary = (
                f"标题情绪：{result.completed_news_count}/{len(ids)} 条已完成，"
                f"新增 {result.task_success_count} 次推理，复用 {result.skipped_existing_count} 条结果。"
            )
            if result.errors:
                raise RuntimeError("FinCUGE 标题情绪分析中断")
            warnings = [f"{len(ids) - result.completed_news_count} 条标题尚未完成情绪分析。"] if result.completed_news_count < len(ids) else []
            return summary, warnings
        result = self.step_runner(CORE_STEPS[0])
        stats = result["analysis_stats"]
        summary = (
            f"模型分析完成 {stats['fully_analyzed_news_count']}/{stats['news_total']} 份材料；"
            "未重复处理已有有效结果。"
        )
        warnings = []
        if (
            result.get("stopped_early")
            or any(run["status"] != "available" for run in result.get("runs", []))
            or stats["unanalyzed_news_count"]
            or stats["partially_analyzed_news_count"]
        ):
            warnings.append("部分材料没有完整的 FinCUGE 结果，缺失处按未分析展示，不生成替代判断。")
        return summary, warnings

    def _index(self, _request):
        result = self.step_runner(CORE_STEPS[1])
        status = result["status"]
        summary = f"索引包含 {status['n_documents']} 份材料，版本 {'已更新' if status['current'] else '未更新'}。"
        warnings = []
        if not status["current"]:
            warnings.append("新闻索引未更新到最新清单；研究简报仍使用真实材料，追问可能读取带标记的旧快照。")
        return summary, warnings

    def _research(self, request: ResearchRunRequest):
        if request.playbook == "policy_tracking":
            result = self.policy_service.generate(request)
            summary = (
                f"政策主题“{result.topic}”命中 {result.coverage['material_count']} 份官方材料，"
                f"保留 {len(result.unknowns)} 项信息缺口。"
            )
            warnings = []
            if result.status == "missing":
                warnings.append("当前官方材料库没有命中该政策主题，未使用媒体或模型生成补位。")
            return summary, warnings, None, {"policy_result": result}
        base_request = self._board_request(request)
        if request.playbook == "period_comparison":
            before = self.board_service.generate(base_request.model_copy(update={
                "published_after": None,
                "published_before": request.period_before,
            }))
            after = self.board_service.generate(base_request.model_copy(update={
                "published_before": request.period_after,
            }))
            comparison = self.board_service.compare_snapshots(before.board_id, after.board_id)
            summary = (
                f"两期证据比较：新增 {len(comparison.added_materials)} 份，"
                f"退出 {len(comparison.removed_materials)} 份，"
                f"版本变化 {len(comparison.changed_materials)} 份；不直接解释为企业事实反转。"
            )
            return summary, [], after, {
                "comparison": comparison,
                "comparison_board": before,
            }
        board = self.board_service.generate(base_request)
        summary = (
            f"已整理 {board.coverage['direct_material_count']} 条近期新闻，"
            f"覆盖 {len(board.coverage['publisher_counts'])} 个发布者。"
        )
        warnings = []
        if board.status == "missing":
            warnings.append("暂未找到与该公司相关的新闻，可尝试调整时间范围或企业名称。")
        return summary, warnings, board, {}

    def _execute(self, run_id: str, after_release=None):
        try:
            run = self._update(
                run_id, status="running", started_at=utc_now(), current_stage="collection"
            )
            request = run.request
            for stage, action in (
                ("collection", self._collect),
                ("analysis", self._analyze),
                ("index", self._index),
            ):
                self._update(run_id, current_stage=stage)
                started_at = utc_now()
                errors = []
                limitations = []
                try:
                    summary, limitations = action(request)
                    status = "partial" if limitations else "available"
                    error = None
                except Exception as exc:
                    logger.exception("Research run stage failed: %s", stage)
                    status = "partial"
                    default_summary = {
                        "collection": "采集未完成，本次使用此前保存的真实材料。",
                        "analysis": "FinCUGE 标题情绪分析未完成，请检查模型服务后重试。",
                        "index": "索引更新失败，研究简报继续生成，追问可能使用带标记的旧快照。",
                    }[stage]
                    summary = getattr(exc, "summary", default_summary)
                    limitations = getattr(exc, "limitations", [summary])
                    errors = getattr(exc, "codes", [f"{stage}:{type(exc).__name__}"])
                    error = ";".join(errors)
                run = self.repository.get(run_id)
                self.repository.save(run.model_copy(update={
                    "steps": [*run.steps, ResearchRunStep(
                        name=stage,
                        status=status,
                        started_at=started_at,
                        finished_at=utc_now(),
                        summary=summary,
                        error=error,
                    )],
                    "errors": [*run.errors, *errors],
                    "limitations": [*run.limitations, *limitations],
                }))

            self._update(run_id, current_stage="research")
            started_at = utc_now()
            try:
                summary, limitations, board, extras = self._research(request)
            except Exception as exc:
                logger.exception("Research board generation failed")
                run = self.repository.get(run_id)
                error = f"research:{type(exc).__name__}"
                self.repository.save(run.model_copy(update={
                    "status": "error",
                    "current_stage": "finished",
                    "steps": [*run.steps, ResearchRunStep(
                        name="research",
                        status="error",
                        started_at=started_at,
                        finished_at=utc_now(),
                        summary="研究简报生成失败。",
                        error=error,
                    )],
                    "finished_at": utc_now(),
                    "errors": [*run.errors, error],
                    "limitations": [*run.limitations, "研究简报生成失败，请重试。"],
                }))
                return
            run = self.repository.get(run_id)
            self.repository.save(run.model_copy(update={
                "status": "partial" if run.limitations or limitations else "available",
                "current_stage": "finished",
                "steps": [*run.steps, ResearchRunStep(
                    name="research",
                    status="partial" if limitations else "available",
                    started_at=started_at,
                    finished_at=utc_now(),
                    summary=summary,
                )],
                "board_id": board.board_id if board else None,
                "board": board,
                **extras,
                "finished_at": utc_now(),
                "limitations": [*run.limitations, *limitations],
            }))
        finally:
            if after_release:
                after_release()
