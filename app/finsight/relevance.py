import re
from dataclasses import dataclass
from typing import Literal


ResearchRelevance = Literal["headline", "mention", "market_roundup"]

MARKET_ROUNDUP_PATTERNS = (
    re.compile(r"\d+\s*只(?:个股|股票)"),
    re.compile(r"个股.*(?:大宗交易|融资|净买入|净卖出|龙虎榜)"),
    re.compile(r"(?:大宗交易|盘后固定价格交易).*(?:排名|交易额|超\d)"),
    re.compile(r"融资客|龙虎榜|资金流向|主力资金"),
)


@dataclass(frozen=True)
class RelevanceAssessment:
    level: ResearchRelevance
    reason: str


def assess_company_relevance(company, news) -> RelevanceAssessment:
    title = news.title or ""
    if any(pattern.search(title) for pattern in MARKET_ROUNDUP_PATTERNS):
        return RelevanceAssessment(
            "market_roundup",
            "标题符合多股行情或交易汇总特征，默认不进入公司经营研究结论。",
        )
    if company.display_name.casefold() in title.casefold() or company.stock_code in title:
        return RelevanceAssessment("headline", "企业名称或股票代码直接出现在标题中。")
    return RelevanceAssessment(
        "mention",
        "企业名称或股票代码未出现在标题中，默认作为低相关提及隔离。",
    )
