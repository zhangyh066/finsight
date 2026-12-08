from uuid import uuid4

from app.finsight.models import CompanyCollectionBatch
from app.schemas import utc_now


class FinSightCompanyService:
    def __init__(self, repository, stock_news):
        self.repository = repository
        self.stock_news = stock_news

    def collect(self, stock_code: str | None = None, limit: int = 100) -> CompanyCollectionBatch:
        if stock_code:
            company = self.repository.get(stock_code)
            if company is None:
                raise KeyError(stock_code)
            if not company.enabled:
                raise ValueError("该企业已移出监控，请先重新加入关注列表")
            targets = [company]
        else:
            targets = self.repository.list()
        started_at = utc_now()
        runs = []
        errors = []
        for company in targets:
            try:
                run = self.stock_news.collect(company.stock_code, limit, company=company)
            except Exception as exc:
                errors.append(f"{company.stock_code}：{type(exc).__name__}: {exc}")
                continue
            runs.append(run)
            errors.extend(f"{company.stock_code}：{error}" for error in run.errors)
        succeeded = sum(run.status != "error" for run in runs)
        failed = len(targets) - succeeded
        status = "available"
        if targets and succeeded == 0:
            status = "error"
        elif failed or any(run.status == "partial" for run in runs):
            status = "partial"
        limitations = [
            "按关注列表串行调用 AKShare，不并发请求上游，不自动调用 FinCUGE。",
            "采集完成后仍需执行模型分析和索引维护；公司关联不证明新闻事实或来源独立性。",
        ]
        if not targets:
            limitations.append("关注列表为空，未调用上游，也未生成替代新闻。")
        return CompanyCollectionBatch(
            batch_id=uuid4().hex,
            status=status,
            started_at=started_at,
            finished_at=utc_now(),
            company_count=len(targets),
            succeeded_count=succeeded,
            failed_count=failed,
            inserted_count=sum(run.inserted_count for run in runs),
            updated_count=sum(run.updated_count for run in runs),
            unchanged_count=sum(run.unchanged_count for run in runs),
            runs=runs,
            errors=errors,
            limitations=limitations,
        )
