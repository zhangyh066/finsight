from uuid import uuid4

from app.finsight.models import (
    EntityHumanLabel,
    SimulatedDisagreement,
    SimulatedEvaluationReport,
    SimulatedReviewRecord,
)
from app.finsight.simulated_evaluation_store import SimulatedEvaluationRepository
from app.schemas import utc_now


POSITIVE = ("增长", "提升", "回购", "获批", "突破", "增持", "盈利", "创新高", "合作")
NEGATIVE = ("下滑", "下降", "处罚", "亏损", "风险", "减持", "调查", "违规", "腰斩")


class SimulatedEvaluationService:
    def __init__(self, news_store, repository, companies):
        self.news = news_store
        self.repository = SimulatedEvaluationRepository(repository._connection)
        self.companies = companies

    @staticmethod
    def _emotion(text):
        positive = sum(text.count(term) for term in POSITIVE)
        negative = sum(text.count(term) for term in NEGATIVE)
        if negative > positive:
            return "消极", {"positive_hits": positive, "negative_hits": negative}
        if positive > negative:
            return "积极", {"positive_hits": positive, "negative_hits": negative}
        return "中性", {"positive_hits": positive, "negative_hits": negative}

    @staticmethod
    def _category(text):
        rules = [
            ("政策", ("政策", "监管", "证监会", "国务院", "财政部", "央行")),
            ("大盘", ("A股", "指数", "股市", "涨停", "跌停", "大盘")),
            ("公司", ("公司", "公告", "回购", "企业", "股东", "财报")),
            ("行业", ("行业", "产业", "产能", "供应链", "销量", "装车量")),
        ]
        for label, terms in rules:
            if any(term in text for term in terms):
                return label, next(term for term in terms if term in text)
        return "经济", "default_macro"

    def _entity(self, news):
        text = f"{news.title}\n{news.content}"
        candidates = []
        for company_id in self.companies.company_ids_for_news(news.news_id):
            company = self.companies.get(company_id.split(":", 1)[-1])
            if company and company.display_name in text:
                candidates.append(company.display_name)
        if not candidates:
            return EntityHumanLabel(entity_type="none", notes="模拟规则未发现关注企业名称直接命中"), None
        entity = sorted(candidates, key=lambda value: (-len(value), text.index(value)))[0]
        return EntityHumanLabel(text=entity, entity_type="organization", notes="模拟规则直接命中关注企业名称"), entity

    def run(self, news_id=None, limit=20, strategy="stratified") -> SimulatedEvaluationReport:
        if news_id:
            record = self.news.get(news_id)
            if record is None:
                raise KeyError(news_id)
            records = [record]
        elif strategy == "latest":
            records = self.news.list(limit=limit)
        elif strategy == "stratified":
            decisions = {}
            for result in self.news.current_analysis():
                if result.task == "emotion":
                    decisions[result.news_id] = result.decision or "missing"
            groups = {}
            for record in self.news.list(limit=100000):
                length = len(record.content)
                length_group = "short" if length < 200 else "medium" if length < 800 else "long"
                key = (record.feed_id, length_group, decisions.get(record.news_id, "missing"))
                groups.setdefault(key, []).append(record)
            records = []
            for index in range(max((len(group) for group in groups.values()), default=0)):
                for key in sorted(groups):
                    group = groups[key]
                    if index < len(group):
                        records.append(group[index])
            records = records[:limit]
        else:
            raise ValueError("未知模拟评审抽样策略")
        self._last_strategy = strategy
        for news in records:
            if not news.content_hash:
                continue
            text = f"{news.title}\n{news.content}"
            emotion, emotion_debug = self._emotion(text)
            category, category_rule = self._category(text)
            entity, raw_entity = self._entity(news)
            raw_output = {
                "emotion_rule": emotion_debug,
                "category_rule": category_rule,
                "entity_rule": raw_entity,
                "notice": "模拟规则预标注，不是人工真值或外部大模型评审。",
                "selection_strategy": strategy,
            }
            record = SimulatedReviewRecord(
                review_id=uuid4().hex,
                news_id=news.news_id,
                content_hash=news.content_hash,
                labels={
                    "emotion": {"label": emotion, "notes": "模拟规则预标注"},
                    "newscat": {"label": category, "product_category": None, "notes": "模拟规则预标注"},
                    "entity": entity,
                },
                prompt_version="simulated-rules-v1",
                generated_at=utc_now(),
                raw_output=raw_output,
                limitations=[
                    "模拟评审只用于预标注、异常发现和待复核队列，不进入人工指标。",
                    "规则无法覆盖所有语义，主体仅接受关注企业名称直接命中。",
                ],
            )
            self.repository.save(record)
        return self.report()

    def report(self) -> SimulatedEvaluationReport:
        current_news = {record.news_id: record.content_hash for record in self.news.list(limit=100000)}
        simulated = [
            record for record in self.repository.list()
            if current_news.get(record.news_id) == record.content_hash
        ]
        analyses = {}
        for result in self.news.current_analysis():
            analyses.setdefault(result.news_id, {})[result.task] = result.answer
        disagreements = []
        for record in simulated:
            outputs = analyses.get(record.news_id, {})
            comparisons = {
                "emotion": record.labels.emotion.label,
                "newscat": record.labels.newscat.label,
                "entity": record.labels.entity.text,
            }
            for task, simulated_answer in comparisons.items():
                model_answer = outputs.get(task)
                normalized_model = None if model_answer in {None, "", "我不确定"} else model_answer
                if simulated_answer != normalized_model:
                    disagreements.append(SimulatedDisagreement(
                        news_id=record.news_id,
                        task=task,
                        model_answer=model_answer,
                        simulated_answer=simulated_answer,
                    ))
        return SimulatedEvaluationReport(
            record_count=len(simulated),
            disagreement_count=len(disagreements),
            disagreements=disagreements,
            generator="simulated_rules_v1",
            selection_strategy=getattr(self, "_last_strategy", "stratified"),
            human_metrics_affected=False,
            limitations=[
                "模拟评审与人工真值分账，disagreement 只表示模拟规则与 FinCUGE 输出不同。",
                "分层抽样按来源、内容长度和 emotion decision 轮询选择，不只取最新新闻。",
                "分歧数量不是模型错误率，不能计算或替代人工 Macro-F1、Precision 或 Recall。",
                "过期正文对应的模拟评审不进入当前报告。",
            ],
        )
