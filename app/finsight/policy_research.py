import hashlib
import json

from app.finsight.models import PolicyResearchResponse, ResearchRunRequest
from app.schemas import EvidenceItem, utc_now
from app.services.evidence_registry import EvidenceRegistry


OFFICIAL_SOURCE_TYPES = {"official_statistics", "exchange_disclosure", "regulator", "company_official"}


class PolicyResearchService:
    def __init__(self, store):
        self.store = store

    def generate(self, request: ResearchRunRequest) -> PolicyResearchResponse:
        topic = request.policy_topic
        if not topic:
            raise ValueError("政策追踪需要明确主题")
        folded = topic.casefold()
        records = self.store.list(
            published_after=request.published_after,
            published_before=request.published_before,
            limit=100000,
        )
        official_matches = []
        excluded_media_count = 0
        for record in records:
            if record.duplicate_of:
                continue
            haystack = f"{record.title}\n{record.content}".casefold()
            if folded not in haystack:
                continue
            if record.source_type in OFFICIAL_SOURCE_TYPES:
                official_matches.append(record)
            else:
                excluded_media_count += 1
        official_matches.sort(
            key=lambda record: record.published_at or record.collected_at,
            reverse=True,
        )
        selected = official_matches[:request.limit]
        evidence = []
        for record in selected:
            evidence.append(EvidenceItem(
                evidence_id=f"{record.news_id}:article",
                kind="news_article",
                source=record.publisher,
                source_locator=record.canonical_url,
                retrieved_at=record.collected_at,
                title=record.title,
                text=f"{record.title}\n{record.content}" if record.content else None,
                url=record.original_url,
                published_at=record.published_at,
                published_at_precision=(
                    record.published_at_precision if record.published_at_precision != "missing" else None
                ),
                value={
                    "news_id": record.news_id,
                    "source_type": record.source_type,
                    "document_type": record.document_type,
                    "document_id": record.document_id,
                    "document_url": str(record.document_url) if record.document_url else None,
                    "reporting_period": record.reporting_period,
                    "content_scope": record.content_scope,
                    "content_rights": record.content_rights,
                    "verification_status": "unverified",
                },
                limitations=[
                    *record.limitations,
                    "官方材料字面命中不表示政策影响、实施效果或因果关系已得到证明。",
                ],
            ))
        registry = EvidenceRegistry()
        for item in evidence:
            registry.register(item)
        unknowns = []
        if not evidence:
            unknowns.append(registry.create_unknown(
                subject=topic,
                predicate="official_policy_materials",
                reason="当前官方来源库没有字面命中的政策材料，未使用媒体转述或模型生成补位。",
                missing_materials=[f"包含“{topic}”且带原始链接和发布时间的官方政策材料"],
            ))
        if any(record.content_scope == "metadata_only" for record in selected):
            unknowns.append(registry.create_unknown(
                subject=topic,
                predicate="policy_content_coverage",
                reason="部分政策材料只有元数据，不能按材料数量宣称正文分析覆盖。",
                missing_materials=["权限允许的完整公告正文或可用正文片段"],
            ))
        if excluded_media_count:
            unknowns.append(registry.create_unknown(
                subject=topic,
                predicate="media_interpretation_separated",
                reason=f"另有 {excluded_media_count} 份非官方来源命中，未混入官方政策证据。",
                missing_materials=["需要媒体观点时，应作为独立来源陈述另行核查"],
            ))
        unknowns.append(registry.create_unknown(
            subject=topic,
            predicate="policy_impact_unknown",
            reason="字面命中只证明存在相关官方材料，不证明政策影响、实施效果或市场方向。",
            missing_materials=["政策执行数据、后续实施材料和独立评估"],
        ))
        manifest_payload = {
            "topic": topic,
            "published_after": request.published_after.isoformat() if request.published_after else None,
            "published_before": request.published_before.isoformat() if request.published_before else None,
            "items": [
                {"news_id": record.news_id, "content_hash": record.content_hash}
                for record in selected
            ],
        }
        manifest_hash = hashlib.sha256(json.dumps(
            manifest_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        publisher_counts = {}
        source_type_counts = {}
        for record in selected:
            publisher_counts[record.publisher] = publisher_counts.get(record.publisher, 0) + 1
            source_type_counts[record.source_type] = source_type_counts.get(record.source_type, 0) + 1
        published = [record.published_at for record in selected if record.published_at]
        return PolicyResearchResponse(
            topic=topic,
            status="missing" if not evidence else "partial",
            published_after=request.published_after,
            published_before=request.published_before,
            evidence=evidence,
            unknowns=unknowns,
            coverage={
                "material_count": len(evidence),
                "metadata_only_count": sum(record.content_scope == "metadata_only" for record in selected),
                "excluded_media_count": excluded_media_count,
                "publisher_counts": publisher_counts,
                "source_type_counts": source_type_counts,
                "earliest_published_at": min(published).isoformat() if published else None,
                "latest_published_at": max(published).isoformat() if published else None,
                "time_filter_basis": "source_published_at",
                "official_candidate_count": len(official_matches),
            },
            manifest_hash=manifest_hash,
            limitations=[
                "政策追踪只按主题字面检索官方材料，不做开放政策摘要、影响预测或投资判断。",
                "官方来源是披露类型，不表示其中所有陈述已经独立核实。",
                f"当前结果生成于 {utc_now().isoformat()}，仅覆盖本地已采集官方材料。",
            ],
        )
