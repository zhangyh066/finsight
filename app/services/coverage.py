from collections import Counter, defaultdict

from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.schemas import (
    ConcentrationMetrics,
    ContentScope,
    DataStatus,
    EventStatus,
    EvidenceCoverageMetrics,
    InvalidMaterial,
    NewsRecord,
    SentimentCount,
    SentimentCoverage,
    SourceCoverage,
    SourceGroupCoverage,
    SourceType,
    SourceTypeCoverage,
    TimeCoverage,
)


MINIMUM_DIAGNOSTIC_EVENTS = 5


class SourceCoverageService:
    def __init__(self, store: SQLiteNewsStore):
        self.store = store

    def measure(self, stock_code: str) -> SourceCoverage:
        company_id = f"cn_share:{stock_code}"
        records = self.store.list(company_id)
        valid, invalid = self._partition_valid(records)
        event_rows = self.store.list_event_rows(company_id)
        confirmed_members = {
            news_id: row["event_id"]
            for row in event_rows
            if row["status"] == EventStatus.confirmed.value
            for news_id in row["material_ids"]
        }
        event_keys = {}
        unverified_event_links = 0
        for record in valid:
            news_id = record.article.news_id
            confirmed_event = confirmed_members.get(news_id)
            if confirmed_event and record.article.event_id == confirmed_event:
                event_keys[news_id] = confirmed_event
            else:
                event_keys[news_id] = f"material:{news_id}"
                if record.article.event_id:
                    unverified_event_links += 1

        distinct_event_count = len(set(event_keys.values()))
        duplicate_rate = (
            round(1 - distinct_event_count / len(valid), 6) if valid else None
        )
        source_types = self._source_types(valid, event_keys)
        source_groups, event_groups = self._source_groups(valid, event_keys)
        concentration = self._concentration(
            valid,
            source_groups,
            event_groups,
            distinct_event_count,
        )
        sample_status = (
            "insufficient" if distinct_event_count < MINIMUM_DIAGNOSTIC_EVENTS else "diagnostic_only"
        )
        sentiment = self._sentiment(valid)
        complete_count = sum(not self._completeness_missing(record) for record in records)
        limitations = [
            "来源覆盖只描述已录入材料，不代表企业完整经营情况或全部舆情。",
            "样本指标是诊断信息，不是客观性评分；多源表述一致不等于事实已独立证实。",
            "候选事件不参与正式重复率统计；未确认事件归属的有效材料各自独立计数。",
        ]
        if invalid:
            limitations.append(f"{len(invalid)} 条材料缺少必要元数据，未纳入正式统计。")
        if concentration.unknown_source_group_material_count:
            limitations.append("部分材料的来源组未确认，未计入已确认独立来源组。")
        return SourceCoverage(
            company_id=company_id,
            status=DataStatus.available if records else DataStatus.missing,
            sample_status=sample_status,
            total_material_count=len(records),
            valid_material_count=len(valid),
            invalid_material_count=len(invalid),
            invalid_materials=invalid,
            distinct_event_count=distinct_event_count,
            event_duplicate_rate=duplicate_rate,
            candidate_event_count=sum(row["status"] == EventStatus.candidate.value for row in event_rows),
            needs_review_event_count=sum(row["status"] == EventStatus.needs_review.value for row in event_rows),
            unverified_event_link_count=unverified_event_links,
            source_types=source_types,
            source_groups=source_groups,
            concentration=concentration,
            time_coverage=self._time_coverage(valid),
            sentiment=sentiment,
            evidence_coverage=self._evidence_coverage(records, complete_count),
            complete_material_count=complete_count,
            evidence_completeness_rate=(round(complete_count / len(records), 6) if records else None),
            limitations=limitations,
        )

    @staticmethod
    def _partition_valid(records: list[NewsRecord]) -> tuple[list[NewsRecord], list[InvalidMaterial]]:
        valid = []
        invalid = []
        for record in records:
            article = record.article
            missing = [
                field for field, value in {
                    "company_id": article.company_id,
                    "source_type": article.source_type,
                    "publisher": article.publisher,
                    "published_at": article.published_at,
                    "original_url": article.original_url,
                }.items() if not value
            ]
            if missing:
                invalid.append(InvalidMaterial(news_id=article.news_id, missing_fields=missing))
            else:
                valid.append(record)
        return valid, invalid

    @staticmethod
    def _completeness_missing(record: NewsRecord) -> list[str]:
        article = record.article
        missing = [
            field for field, value in {
                "company_id": article.company_id,
                "title": article.title,
                "source_name": article.source_name,
                "publisher": article.publisher,
                "published_at": article.published_at,
                "original_url": article.original_url,
            }.items() if not value
        ]
        if article.content_scope != ContentScope.metadata_only and not article.text.strip():
            missing.append("text")
        return missing

    @staticmethod
    def _source_types(records: list[NewsRecord], event_keys: dict[str, str]) -> list[SourceTypeCoverage]:
        material_counts = Counter(record.article.source_type for record in records)
        event_types = defaultdict(set)
        for record in records:
            event_types[event_keys[record.article.news_id]].add(record.article.source_type)
        event_counts = Counter(
            source_type
            for types in event_types.values()
            for source_type in types
        )
        return [
            SourceTypeCoverage(
                source_type=source_type,
                material_count=material_counts[source_type],
                event_count=event_counts[source_type],
            )
            for source_type in SourceType
        ]

    @staticmethod
    def _source_groups(
        records: list[NewsRecord],
        event_keys: dict[str, str],
    ) -> tuple[list[SourceGroupCoverage], dict[str, set[str]]]:
        counts = Counter(
            record.article.source_group_id
            for record in records
            if record.article.source_group_id
        )
        event_groups = defaultdict(set)
        for record in records:
            if record.article.source_group_id:
                event_groups[event_keys[record.article.news_id]].add(record.article.source_group_id)
        groups = [
            SourceGroupCoverage(source_group_id=group, material_count=count)
            for group, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ]
        return groups, event_groups

    @staticmethod
    def _concentration(
        records: list[NewsRecord],
        source_groups: list[SourceGroupCoverage],
        event_groups: dict[str, set[str]],
        distinct_event_count: int,
    ) -> ConcentrationMetrics:
        unknown_count = sum(not record.article.source_group_id for record in records)
        single = sum(len(groups) == 1 for groups in event_groups.values())
        multi = sum(len(groups) >= 2 for groups in event_groups.values())
        unknown_events = max(0, distinct_event_count - len(event_groups))
        hhi = None
        max_share = None
        if distinct_event_count < MINIMUM_DIAGNOSTIC_EVENTS:
            status = "insufficient"
            reason = "已确认的不同事件少于 5 个，来源集中度数据不足。"
        elif unknown_count:
            status = "insufficient"
            reason = "存在未确认来源组的材料，不能计算完整的来源集中度。"
        elif records:
            status = "diagnostic_only"
            reason = "HHI 按有效材料计算，仅作诊断，不代表信息完整性或客观性。"
            hhi = round(sum((group.material_count / len(records)) ** 2 for group in source_groups), 6)
            max_share = round(max(group.material_count for group in source_groups) / len(records), 6)
        else:
            status = "insufficient"
            reason = "没有有效材料。"
        return ConcentrationMetrics(
            status=status,
            reason=reason,
            hhi=hhi,
            max_source_group_share=max_share,
            independent_source_group_count=len(source_groups),
            unknown_source_group_material_count=unknown_count,
            single_source_event_count=single,
            multi_source_event_count=multi,
            unknown_independence_event_count=unknown_events,
        )

    @staticmethod
    def _evidence_coverage(records: list[NewsRecord], complete_count: int) -> EvidenceCoverageMetrics:
        def rate(count: int) -> float | None:
            return round(count / len(records), 6) if records else None

        return EvidenceCoverageMetrics(
            core_metadata_text_completeness_rate=rate(complete_count),
            original_checked_rate=rate(sum(
                record.article.verification_status.value == "original_checked" for record in records
            )),
            live_url_access_rate=None,
            live_url_access_status="not_measured",
            text_or_excerpt_coverage_rate=rate(sum(bool(record.article.text.strip()) for record in records)),
            full_text_scope_rate=rate(sum(
                record.article.content_scope.value == "full_text" for record in records
            )),
            excerpt_scope_rate=rate(sum(
                record.article.content_scope.value == "excerpt" for record in records
            )),
            analysis_rights_coverage=rate(sum(
                record.article.content_rights.value in {"full_text", "excerpt_only"} for record in records
            )),
            source_group_coverage=rate(sum(bool(record.article.source_group_id) for record in records)),
            source_independence_known_coverage=rate(sum(
                record.article.source_independence.value != "unknown" for record in records
            )),
            verification_notes_coverage=rate(sum(bool(record.article.verification_notes) for record in records)),
            fact_independence_status="not_assessed",
        )

    @staticmethod
    def _time_coverage(records: list[NewsRecord]) -> TimeCoverage:
        if not records:
            return TimeCoverage()
        dates = [record.article.published_at for record in records]
        earliest = min(dates)
        latest = max(dates)
        return TimeCoverage(
            earliest_published_at=earliest,
            latest_published_at=latest,
            publication_day_count=len({value.date() for value in dates}),
            time_span_days=(latest.date() - earliest.date()).days,
        )

    @staticmethod
    def _sentiment(records: list[NewsRecord]) -> SentimentCoverage:
        eligible = [
            record for record in records
            if record.article.content_scope != ContentScope.metadata_only
        ]
        counts = Counter(record.analysis.emotion.answer for record in eligible)
        return SentimentCoverage(
            status="insufficient" if len(eligible) < MINIMUM_DIAGNOSTIC_EVENTS else "diagnostic_only",
            sample_count=len(eligible),
            distribution=[
                SentimentCount(label=label, count=count)
                for label, count in sorted(counts.items())
            ],
        )
