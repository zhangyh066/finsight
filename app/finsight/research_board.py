import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

from app.finsight.claims import FinSightClaimBuilder
from app.finsight.comparison import compare_items
from app.finsight.models import (
    CompanyNewsItem,
    ResearchBoardRequest,
    ResearchBoardResponse,
    ResearchBoardSummary,
    ResearchCompareResponse,
    ResearchMaterialRevision,
    ResearchSnapshotDiffResponse,
)
from app.finsight.relevance import assess_company_relevance
from app.finsight.research_board_store import ResearchBoardRepository
from app.schemas import utc_now
from app.services.deduplication import deduplicate_news_by_title
from app.services.evidence_registry import EvidenceRegistry


class FinSightResearchBoardService:
    def __init__(self, store, companies, repository=None):
        self.store = store
        self.companies = companies
        self.repository = repository or ResearchBoardRepository(store)

    def _analyses(self):
        analyses = {}
        for result in self.store.current_analysis():
            analyses.setdefault(result.news_id, []).append(result)
        return analyses

    @staticmethod
    def _published_key(item):
        return item.news.published_at or datetime.min.replace(tzinfo=timezone.utc)

    def _select(self, request: ResearchBoardRequest):
        company = self.companies.get(request.stock_code)
        if company is None:
            raise KeyError(request.stock_code)
        all_items = self.companies.news(request.stock_code, limit=100000)
        direct = [item for item in all_items if item.match_type != "upstream_only"]
        upstream_only_count = len(all_items) - len(direct)
        direct_before_time_filter_count = len(direct)
        if request.published_after:
            direct = [item for item in direct if item.news.published_at and item.news.published_at >= request.published_after]
        if request.published_before:
            direct = [item for item in direct if item.news.published_at and item.news.published_at <= request.published_before]
        direct.sort(key=self._published_key, reverse=True)
        relevance = {
            item.news_id: assess_company_relevance(company, item.news, item.match_type)
            for item in direct
        }
        relevant = [
            item for item in direct
            if request.include_low_relevance or relevance[item.news_id].level == "headline"
        ]
        by_id = {item.news_id: item for item in relevant}
        unique = deduplicate_news_by_title([item.news for item in relevant])
        relevant = [by_id[record.news_id] for record in unique]
        duplicate_title_count = len(by_id) - len(relevant)
        return company, direct, relevant, relevance, upstream_only_count, direct_before_time_filter_count, duplicate_title_count

    def selected_news_ids(self, request: ResearchBoardRequest) -> list[str]:
        return [item.news_id for item in self._select(request)[2][:request.limit]]

    def generate(self, request: ResearchBoardRequest) -> ResearchBoardResponse:
        company, direct, relevant, relevance, upstream_only_count, direct_before_time_filter_count, duplicate_title_count = self._select(request)
        candidate_count = len(direct)
        exclusion_counts = {
            level: 0 if request.include_low_relevance else sum(
                assessment.level == level for assessment in relevance.values()
            )
            for level in ("mention", "market_roundup")
        }
        excluded_count = sum(exclusion_counts.values())
        items = relevant[:request.limit]
        registry = EvidenceRegistry()
        ledger = FinSightClaimBuilder(company, registry, self._analyses()).build(items)
        comparisons = compare_items(items, items, company, limit=request.comparison_limit) if request.comparison_limit else []
        unknowns = []

        def unknown(predicate, reason, missing):
            unknowns.append(registry.create_unknown(
                subject=company.display_name,
                company_id=company.company_id,
                predicate=predicate,
                reason=reason,
                missing_materials=missing,
            ))

        if not direct:
            unknown(
                "direct_company_materials",
                "当前时间和公司关联范围内没有可直接使用的原始材料。",
                ["包含企业名称或股票代码、来源链接和发布时间的原始材料"],
            )
        elif not items:
            unknown(
                "research_relevance",
                "直接材料均未通过默认研究相关性筛选；可以显式纳入低相关材料后重新核查。",
                ["标题直接涉及该企业、且具有具体公司事件或经营信息的材料"],
            )
        manifest_payload = {
            "stock_code": request.stock_code,
            "question": request.question,
            "published_after": request.published_after.isoformat() if request.published_after else None,
            "published_before": request.published_before.isoformat() if request.published_before else None,
            "include_low_relevance": request.include_low_relevance,
            "items": [
                {"news_id": item.news_id, "content_hash": item.news.content_hash}
                for item in items
            ],
        }
        manifest_hash = hashlib.sha256(json.dumps(
            manifest_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        decisions = {}
        for decision in ledger.decisions.values():
            key = decision or "missing"
            decisions[key] = decisions.get(key, 0) + 1
        publishers = {}
        for item in items:
            publishers[item.news.publisher] = publishers.get(item.news.publisher, 0) + 1
        published = [item.news.published_at for item in items if item.news.published_at]
        limitations = []
        if upstream_only_count:
            limitations.append(f"财经频道中有 {upstream_only_count} 条材料未直接提及该公司。")
        if excluded_count:
            limitations.append(
                f"默认隔离了 {excluded_count} 份低相关提及或多股行情汇总；它们仍保留在新闻底账，不计入本板结论。"
            )
        if request.include_low_relevance:
            limitations.append("本次显式纳入低相关提及和行情汇总，分栏数量不代表高相关公司事件数量。")
        if len(relevant) > len(items):
            limitations.append(f"符合本次相关性范围的材料共 {len(relevant)} 份，本板按上限使用 {len(items)} 份。")
        status = "missing" if not ledger.claims else "partial"
        response = ResearchBoardResponse(
            board_id=f"board:{uuid4().hex}",
            status=status,
            company=company,
            question=request.question,
            created_at=utc_now(),
            input_manifest_hash=manifest_hash,
            claims=ledger.claims,
            perspectives=ledger.perspectives,
            decisions=ledger.decisions,
            evidence=ledger.evidence,
            comparisons=comparisons,
            unknowns=unknowns,
            coverage={
                "direct_material_count": len(items),
                "direct_candidate_count": candidate_count,
                "direct_before_time_filter_count": direct_before_time_filter_count,
                "excluded_by_time_filter_count": direct_before_time_filter_count - candidate_count,
                "published_after": request.published_after.isoformat() if request.published_after else None,
                "published_before": request.published_before.isoformat() if request.published_before else None,
                "time_filter_basis": "source_published_at",
                "included_low_relevance_count": sum(
                    relevance[item.news_id].level != "headline" for item in items
                ),
                "excluded_low_relevance_count": excluded_count,
                "duplicate_title_count": duplicate_title_count,
                "excluded_mention_count": exclusion_counts["mention"],
                "excluded_market_roundup_count": exclusion_counts["market_roundup"],
                "include_low_relevance": request.include_low_relevance,
                "upstream_only_count": upstream_only_count,
                "publisher_counts": publishers,
                "model_decision_counts": decisions,
                "comparison_count": len(comparisons),
                "earliest_published_at": min(published).isoformat() if published else None,
                "latest_published_at": max(published).isoformat() if published else None,
                "content_scope": "excerpt_or_necessary_excerpt",
            },
            limitations=limitations,
            trace_id=uuid4().hex,
        )
        return self.repository.save(response)

    def get(self, board_id: str) -> ResearchBoardResponse | None:
        return self.repository.get(board_id)

    @staticmethod
    def _summary(board: ResearchBoardResponse) -> ResearchBoardSummary:
        return ResearchBoardSummary(
            board_id=board.board_id,
            company_id=board.company.company_id,
            stock_code=board.company.stock_code,
            company_name=board.company.display_name,
            question=board.question,
            status=board.status,
            created_at=board.created_at,
            published_after=board.coverage.get("published_after"),
            published_before=board.coverage.get("published_before"),
            material_count=board.coverage.get("direct_material_count", 0),
            input_manifest_hash=board.input_manifest_hash,
        )

    def list(self, stock_code: str, limit: int = 50) -> list[ResearchBoardSummary]:
        company = self.companies.get(stock_code)
        if company is None:
            raise KeyError(stock_code)
        return [
            self._summary(board)
            for board in self.repository.list(company.company_id, limit=limit)
        ]

    def compare_snapshots(self, before_board_id: str, after_board_id: str) -> ResearchSnapshotDiffResponse:
        if before_board_id == after_board_id:
            raise ValueError("请选择两个不同的研究快照")
        before = self.get(before_board_id)
        after = self.get(after_board_id)
        if before is None or after is None:
            raise KeyError("研究快照不存在")
        if before.company.company_id != after.company.company_id:
            raise ValueError("只能比较同一企业的研究快照")
        if after.created_at < before.created_at:
            raise ValueError("对比快照的生成时间早于基准快照，请调整前后顺序")

        before_materials = {item.evidence_id: item for item in before.evidence if item.kind == "news_article"}
        after_materials = {item.evidence_id: item for item in after.evidence if item.kind == "news_article"}
        shared_material_ids = before_materials.keys() & after_materials.keys()
        changed_materials = [
            ResearchMaterialRevision(
                evidence_id=evidence_id,
                before=before_materials[evidence_id],
                after=after_materials[evidence_id],
            )
            for evidence_id in sorted(shared_material_ids)
            if before_materials[evidence_id] != after_materials[evidence_id]
        ]
        unchanged_material_count = sum(
            before_materials[evidence_id] == after_materials[evidence_id]
            for evidence_id in shared_material_ids
        )
        before_claims = {claim.claim_id: claim for claim in before.claims}
        after_claims = {claim.claim_id: claim for claim in after.claims}
        before_unknowns = {claim.claim_id: claim for claim in before.unknowns}
        after_unknowns = {claim.claim_id: claim for claim in after.unknowns}
        added_materials = [after_materials[key] for key in sorted(after_materials.keys() - before_materials.keys())]
        removed_materials = [before_materials[key] for key in sorted(before_materials.keys() - after_materials.keys())]
        added_claims = [after_claims[key] for key in sorted(after_claims.keys() - before_claims.keys())]
        removed_claims = [before_claims[key] for key in sorted(before_claims.keys() - after_claims.keys())]
        new_unknowns = [after_unknowns[key] for key in sorted(after_unknowns.keys() - before_unknowns.keys())]
        absent_unknowns = [before_unknowns[key] for key in sorted(before_unknowns.keys() - after_unknowns.keys())]
        changes = [
            added_materials, removed_materials, changed_materials,
            added_claims, removed_claims, new_unknowns, absent_unknowns,
        ]
        return ResearchSnapshotDiffResponse(
            before=self._summary(before),
            after=self._summary(after),
            added_materials=added_materials,
            removed_materials=removed_materials,
            changed_materials=changed_materials,
            added_claims=added_claims,
            removed_claims=removed_claims,
            new_unknowns=new_unknowns,
            absent_unknowns=absent_unknowns,
            unchanged_material_count=unchanged_material_count,
            unchanged_claim_count=len(before_claims.keys() & after_claims.keys()),
            unchanged_unknown_count=len(before_unknowns.keys() & after_unknowns.keys()),
            changes_detected=any(changes),
            limitations=[
                "差异只比较两个已保存证据视图，不判断企业事实被证明、推翻或解决。",
                "材料增减同时受公开时间截断、相关性开关和数量上限影响，不能全部归因为新事件发生。",
                "不再出现的未知事项只表示该快照未保留同一缺口，不等于已经取得补充证据。",
            ],
        )

    def _company_subject(self, news_id: str):
        ids = self.companies.company_ids_for_news(news_id)
        return ids[0] if ids else "unknown"

    def _association(self, news_id: str) -> CompanyNewsItem:
        record = self.store.get(news_id)
        if record is None:
            raise KeyError(news_id)
        subject = self._company_subject(news_id)
        code = subject.split(":", 1)[-1] if subject != "unknown" else "000000"
        return CompanyNewsItem(
            company_id=subject if subject != "unknown" else "cn_share:000000",
            news_id=news_id,
            query_stock_code=code,
            matched_alias=None,
            match_type="upstream_only",
            first_collected_at=record.collected_at,
            last_collected_at=record.collected_at,
            news=record,
        )

    def compare(self, left_news_id: str, right_news_id: str) -> ResearchCompareResponse:
        if left_news_id == right_news_id:
            raise ValueError("请选择两条不同的新闻")
        left = self._association(left_news_id)
        right = self._association(right_news_id)
        comparisons = compare_items([left], [right], self._company_subject(left_news_id), self._company_subject(right_news_id))
        limitations = [
            "对照只描述文本、数值和口径差异，不判断哪一来源真实。",
            "缺少明确主体、指标、期间或单位时返回不可比，不强行判断冲突。",
        ]
        return ResearchCompareResponse(
            status="available" if comparisons else "partial",
            left=left.news,
            right=right.news,
            comparisons=comparisons,
            limitations=limitations,
        )
