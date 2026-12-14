import json
import re
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from app.finsight.models import ResearchRunRequest


PLAYBOOKS = {"company_event_review", "period_comparison", "policy_tracking"}
DATE_PATTERN = re.compile(r"(20\d{2})[年\-/](\d{1,2})[月\-/](\d{1,2})日?")
COMPARE_MARKERS = re.compile(r"对比|比较|相比|前后|变化")
POLICY_MARKERS = re.compile(r"政策|监管|央行|财政部|证监会|国务院|国家发展改革委")
TOPIC_NOISE = re.compile(
    r"最近|近期|最新|目前|有哪些|什么|如何|怎么样|相关|材料|报道|公告|追踪|后续|一下|请|帮我|查看|了解|动态|变化|官方|的|了|呢|？|\?|，|。"
)


@dataclass(frozen=True)
class PlaybookDecision:
    request: ResearchRunRequest
    method: str
    reason: str


def cutoff(value: str) -> datetime:
    match = re.fullmatch(r"(20\d{2})-(\d{1,2})-(\d{1,2})", value)
    if not match:
        raise ValueError("日期格式无效")
    year, month, day = map(int, match.groups())
    local = datetime(year, month, day, 23, 59, 59, 999000, tzinfo=ZoneInfo("Asia/Shanghai"))
    return local.astimezone(ZoneInfo("UTC"))


def clean_topic(question: str) -> str | None:
    topic = " ".join(TOPIC_NOISE.sub(" ", question).split()).strip()
    if not topic:
        return None
    for organization in ("国家统计局", "中国人民银行", "央行", "财政部", "证监会", "国务院", "国家发展改革委"):
        if topic.startswith(organization):
            suffix = topic[len(organization):].strip()
            if suffix in {"", "政策", "政策材料", "公告", "监管"}:
                return organization
    return topic


class ResearchPlaybookPlanner:
    def __init__(self, rewriter=None, entity_aliases=None, now=None):
        self.rewriter = rewriter
        self.entity_aliases = entity_aliases or {}
        self.now = now or (lambda: datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat())

    def _validate(self, request: ResearchRunRequest, method: str, reason: str) -> PlaybookDecision:
        if request.playbook == "auto":
            raise ValueError("研究类型尚未确定，请明确公司研究、两期比较或政策追踪")
        if request.playbook not in PLAYBOOKS:
            raise ValueError("不支持的研究工作手册")
        if request.playbook == "period_comparison":
            if not request.period_before or not request.period_after:
                raise ValueError("两期比较需要两个明确的截止日期")
            if request.period_before >= request.period_after:
                raise ValueError("基准截止日期必须早于对比截止日期")
        if request.playbook == "policy_tracking":
            if not request.policy_topic or len(request.policy_topic) > 100:
                raise ValueError("政策追踪需要 1–100 字符的明确主题")
        elif not request.stock_code:
            raise ValueError("公司研究需要六位企业代码")
        return PlaybookDecision(request=request, method=method, reason=reason)

    def _rule_plan(self, request: ResearchRunRequest) -> PlaybookDecision | None:
        if request.playbook != "auto":
            return self._validate(request, "explicit", "用户明确选择研究工作手册")
        dates = []
        for match in DATE_PATTERN.finditer(request.question):
            year, month, day = map(int, match.groups())
            try:
                dates.append(cutoff(f"{year:04d}-{month:02d}-{day:02d}"))
            except ValueError:
                continue
        if COMPARE_MARKERS.search(request.question) and len(dates) == 2:
            return self._validate(request.model_copy(update={
                "playbook": "period_comparison",
                "period_before": dates[0],
                "period_after": dates[1],
            }), "rules", "识别两个明确截止日期，执行两期证据比较")
        if request.playbook == "auto" and not COMPARE_MARKERS.search(request.question):
            if not request.stock_code:
                for name, code in self.entity_aliases.items():
                    if name.casefold() in request.question.casefold():
                        request = request.model_copy(update={
                            "stock_code": code,
                            "company_name": request.company_name or name,
                        })
                        break
            if request.stock_code and not POLICY_MARKERS.search(request.question):
                return self._validate(request.model_copy(update={
                    "playbook": "company_event_review"
                }), "rules", "按企业代码执行公司事件复核")
            if POLICY_MARKERS.search(request.question):
                topic = request.policy_topic or clean_topic(request.question)
                if topic:
                    return self._validate(request.model_copy(update={
                        "playbook": "policy_tracking",
                        "policy_topic": topic,
                    }), "rules", "按明确政策主题检索官方材料")
        return None

    def _model_plan(self, request: ResearchRunRequest) -> PlaybookDecision:
        if self.rewriter is None:
            raise ValueError("无法明确研究类型，请给出企业代码、两个截止日期或具体政策主题")
        payload = {
            "question": request.question,
            "known_company_aliases": self.entity_aliases,
            "current_date": self.now(),
            "current_request": request.model_dump(exclude={"playbook"}, mode="json"),
        }
        messages = [
            {
                "role": "system",
                "content": (
                    "你是财经研究工作手册解析器，不回答金融问题。只输出一个完整 JSON 对象，"
                    "不得输出解释、Markdown 或省略号。playbook 只能是 company_event_review、"
                    "period_comparison、policy_tracking，禁止 auto 和其它值。不得生成新闻、财务数字、"
                    "未知企业、证据 ID 或链接。公司研究需要六位 stock_code；两期比较需要 period_before "
                    "和 period_after；政策追踪需要 policy_topic。日期使用 YYYY-MM-DD，无法确定就拒绝。"
                    "合法输出示例一：{\"playbook\":\"company_event_review\",\"stock_code\":\"300750\","
                    "\"company_name\":\"宁德时代\",\"policy_topic\":null,\"period_before\":null,"
                    "\"period_after\":null,\"needs_clarification\":false,\"reason\":\"公司事件复核\"}。"
                    "合法输出示例二：{\"playbook\":\"period_comparison\",\"stock_code\":\"300750\","
                    "\"company_name\":\"宁德时代\",\"policy_topic\":null,"
                    "\"period_before\":\"2024-12-31\",\"period_after\":\"2025-12-31\","
                    "\"needs_clarification\":false,\"reason\":\"两期证据比较\"}。"
                    "合法输出示例三：{\"playbook\":\"policy_tracking\",\"stock_code\":null,"
                    "\"company_name\":null,\"policy_topic\":\"财政政策\",\"period_before\":null,"
                    "\"period_after\":null,\"needs_clarification\":false,\"reason\":\"政策材料追踪\"}。"
                    "无法确定时必须输出：{\"playbook\":\"company_event_review\",\"stock_code\":null,"
                    "\"company_name\":null,\"policy_topic\":null,\"period_before\":null,"
                    "\"period_after\":null,\"needs_clarification\":true,\"reason\":\"研究范围不明确\"}。"
                ),
            },
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        try:
            result = self.rewriter.base_generate(messages, max_new_tokens=256)
            text = result["text"].strip()
            if text.startswith("```"):
                text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            candidate = json.loads(text)
        except Exception as exc:
            raise ValueError("原始 Qwen3 研究计划解析失败，请改用明确企业代码、日期或政策主题") from exc
        if not isinstance(candidate, dict):
            raise ValueError("模型研究计划不是对象")
        if candidate.get("needs_clarification"):
            raise ValueError(str(candidate.get("reason") or "研究问题存在歧义，请补充明确范围"))
        playbook = candidate.get("playbook")
        stock_code = candidate.get("stock_code") or request.stock_code
        if stock_code and stock_code not in self.entity_aliases.values() and stock_code not in request.question:
            raise ValueError("模型给出了问题中不存在的企业代码，已拒绝执行")
        period_before = candidate.get("period_before") or request.period_before
        period_after = candidate.get("period_after") or request.period_after
        if isinstance(period_before, str):
            period_before = cutoff(period_before)
        if isinstance(period_after, str):
            period_after = cutoff(period_after)
        policy_topic = candidate.get("policy_topic") or request.policy_topic
        if policy_topic and (re.search(r"https?://|(?:news|event|board):", policy_topic)):
            raise ValueError("模型政策主题包含不允许的链接或证据 ID")
        company_name = candidate.get("company_name") or request.company_name
        if company_name and company_name not in self.entity_aliases and company_name not in request.question:
            raise ValueError("模型给出了未知企业名称，已拒绝执行")
        if period_before and period_after and period_before > period_after:
            period_before, period_after = period_after, period_before
        planned = request.model_copy(update={
            "playbook": playbook,
            "stock_code": stock_code,
            "company_name": company_name,
            "policy_topic": policy_topic,
            "period_before": period_before,
            "period_after": period_after,
        })
        return self._validate(planned, "qwen3_base", "原始 Qwen3 仅生成研究计划，已通过本地类型与参数校验")

    def plan(self, request: ResearchRunRequest) -> PlaybookDecision:
        ruled = self._rule_plan(request)
        if ruled is not None:
            return ruled
        return self._model_plan(request)
