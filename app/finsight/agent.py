import hashlib
import re
import time
from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.finsight.agent_tools import AgentError, article_evidence, event_evidence
from app.finsight.conversation import ConversationResolver
from app.services.deduplication import deduplicate_news_by_title
from app.finsight.models import (
    AgentAskRequest,
    AgentClaim,
    AgentConversationContext,
    AgentCoverage,
    AgentResponse,
    AgentToolTrace,
)


GENERIC_PHRASES = [
    "最近一个月", "最近一周", "最近三天", "有哪些", "有什么", "发生了什么", "相关报道", "请告诉我",
    "重要财经", "重要", "近期", "最近", "今天", "本周", "产业", "新闻", "事件", "报道", "怎么样",
    "如何", "一下", "请", "变化", "的",
]


class AgentPlanner:
    NEWS_ID = re.compile(r"news:[0-9a-f]{24}")
    EVENT_ID = re.compile(r"event:[0-9a-f]{24}")
    ENTITY_ALIASES = {
        "宁德时代": ["宁德时代", "CATL", "300750"],
        "贵州茅台": ["贵州茅台", "600519"],
        "中国平安": ["中国平安", "601318"],
        "比亚迪": ["比亚迪", "002594"],
    }

    def __init__(self, now, entity_aliases=None):
        self.now = now
        self.entity_aliases = self.ENTITY_ALIASES if entity_aliases is None else entity_aliases

    def time_range(self, question):
        local = self.now.astimezone(ZoneInfo("Asia/Shanghai"))
        explicit = re.search(r"(20\d{2})年(\d{1,2})月(\d{1,2})日", question)
        if explicit:
            year, month, day = map(int, explicit.groups())
            start = datetime(year, month, day, tzinfo=ZoneInfo("Asia/Shanghai"))
            return start, start + timedelta(days=1), "指定日期"
        if "最近一周" in question or "最近7天" in question or "近一周" in question:
            return local - timedelta(days=7), local, "最近一周"
        if "最近一个月" in question or "最近30天" in question or "近一个月" in question:
            return local - timedelta(days=30), local, "最近一个月"
        if "最近三天" in question or "最近3天" in question:
            return local - timedelta(days=3), local, "最近三天"
        if "今天" in question:
            start = local.replace(hour=0, minute=0, second=0, microsecond=0)
            return start, start + timedelta(days=1), "今天"
        if "近期" in question or "最近" in question:
            return local - timedelta(days=30), local, "近期（默认30天）"
        return None, None, "当前索引全部时间范围"

    def clean_query(self, question):
        query = question
        query = re.sub(r"20\d{2}年\d{1,2}月\d{1,2}日", " ", query)
        for phrase in sorted(GENERIC_PHRASES, key=len, reverse=True):
            query = query.replace(phrase, " ")
        return " ".join(query.split()).strip(" ？?。")

    def plan(self, question):
        news_ids = list(dict.fromkeys(self.NEWS_ID.findall(question)))
        event_ids = list(dict.fromkeys(self.EVENT_ID.findall(question)))
        start, end, scope = self.time_range(question)
        if "对比" in question:
            return {
                "intent": "compare",
                "news_ids": news_ids,
                "needs_input": len(news_ids) != 2,
                "start_at": start,
                "end_at": end,
                "scope": scope,
            }
        if event_ids:
            return {"intent": "event_detail", "event_id": event_ids[0], "start_at": start, "end_at": end, "scope": scope}
        if news_ids:
            return {"intent": "news_detail", "news_id": news_ids[0], "start_at": start, "end_at": end, "scope": scope}
        query = self.clean_query(question)
        matched_companies = [
            name for name, aliases in self.entity_aliases.items()
            if any(candidate.casefold() in question.casefold() for candidate in aliases)
        ]
        required_terms = list(dict.fromkeys(
            alias
            for name in matched_companies
            for alias in self.entity_aliases[name]
        ))
        if "经营" in query:
            subject = query.split("经营", 1)[0].strip(" 。？?。")
            if subject and subject not in required_terms:
                required_terms.append(subject)
        return {
            "intent": "general",
            "query": query,
            "required_terms": required_terms,
            "matched_companies": matched_companies,
            "needs_input": not query and not any(marker in question for marker in ["新闻", "财经", "最近", "今天"]),
            "start_at": start,
            "end_at": end,
            "scope": scope,
        }


class FinSightAgent:
    def __init__(self, repository, tools, now, companies=None, query_rewriter=None):
        self.repository = repository
        self.tools = tools
        self.now = now
        self.companies = companies
        self.conversations = ConversationResolver(query_rewriter)
        self.max_tool_calls = 4
        self.max_seconds = 30

    def entity_aliases(self):
        aliases = {
            name: list(values) for name, values in AgentPlanner.ENTITY_ALIASES.items()
        }
        if self.companies is not None:
            for company in self.companies.list(include_disabled=True):
                aliases[company.display_name] = [company.display_name, company.stock_code]
        return aliases

    def _conversation_context(self, plan, resolved_question, evidence, previous, research_run_id=None):
        matched = plan.get("matched_companies", [])
        company_name = matched[0] if len(matched) == 1 else None
        if not matched and previous is not None:
            company_name = previous.active_company_name
        aliases = self.entity_aliases()
        stock_code = None
        if company_name:
            stock_code = next(
                (alias for alias in aliases.get(company_name, []) if re.fullmatch(r"\d{6}", alias)),
                None,
            )
        return AgentConversationContext(
            research_run_id=research_run_id,
            active_company_name=company_name,
            active_stock_code=stock_code,
            active_event_id=plan.get("event_id") or (
                previous.active_event_id if previous is not None else None
            ),
            time_scope=plan.get("scope", "当前索引全部时间范围"),
            start_at=plan.get("start_at"),
            end_at=plan.get("end_at"),
            focused_evidence_ids=[item.evidence_id for item in evidence],
            last_resolved_question=resolved_question,
        )

    @staticmethod
    def _claim(text, claim_type, evidence_ids, quote=None, rule_id=None):
        identity = f"{claim_type}|{text}|{'|'.join(sorted(evidence_ids))}"
        return AgentClaim(
            claim_id="claim:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24],
            claim_type=claim_type,
            text=text,
            evidence_ids=evidence_ids,
            support_status="supported" if claim_type != "unknown" else "unknown",
            quote=quote,
            rule_id=rule_id,
        )

    @staticmethod
    def _validate(claims, evidence):
        evidence_by_id = {item.evidence_id: item for item in evidence}
        for claim in claims:
            if claim.claim_type == "unknown":
                continue
            if not claim.evidence_ids:
                raise AgentError("evidence_validation_failed", "结论缺少证据")
            for evidence_id in claim.evidence_ids:
                if evidence_id not in evidence_by_id:
                    raise AgentError("evidence_validation_failed", f"未知 evidence_id：{evidence_id}")
            if claim.claim_type == "source_statement":
                if not claim.quote or any(
                    claim.quote not in evidence_by_id[evidence_id].text
                    for evidence_id in claim.evidence_ids
                ):
                    raise AgentError("evidence_validation_failed", "来源陈述不在对应原文中")
            if claim.claim_type == "fact" and claim.rule_id not in {
                "event_member_count", "comparison", "database_count",
            }:
                raise AgentError("evidence_validation_failed", "事实结论缺少允许的计算规则")

    @staticmethod
    def _result_ids(result):
        if isinstance(result, dict):
            records = result.get("records", [])
            ids = [f"{record.news_id}:article" for record in records]
            if result.get("detail"):
                ids.insert(0, f"{result['detail'].event.event_id}:archive")
            if result.get("left") and result.get("right"):
                ids.extend([
                    f"{result['left'].news_id}:article",
                    f"{result['right'].news_id}:article",
                ])
            return list(dict.fromkeys(ids))
        if isinstance(result, list):
            ids = []
            for item in result:
                if hasattr(item, "event"):
                    ids.append(f"{item.event.event_id}:archive")
                elif hasattr(item, "news_id"):
                    ids.append(f"{item.news_id}:article")
            return ids
        if hasattr(result, "event"):
            return [f"{result.event.event_id}:archive"]
        if hasattr(result, "news_id"):
            return [f"{result.news_id}:article"]
        return []

    def run(self, request: AgentAskRequest) -> AgentResponse:
        started = time.perf_counter()
        created_at = self.now()
        session_id = uuid4().hex
        conversation_id = request.conversation_id or f"conv:{uuid4().hex}"
        previous_context = self.repository.context(conversation_id)
        research_run_id = request.research_run_id or (
            previous_context.research_run_id if previous_context is not None else None
        )
        history = self.repository.history(conversation_id, limit=8)
        parent_session_id = history[-1].session_id if history else None
        aliases = self.entity_aliases()
        rewrite = self.conversations.resolve(
            request.question, previous_context, history, aliases
        )
        self.repository.start(
            session_id,
            request.question,
            created_at,
            conversation_id=conversation_id,
            parent_session_id=parent_session_id,
            resolved_question=rewrite.query,
            turn_sequence=self.repository.next_sequence(conversation_id),
        )
        response_fields = {
            "conversation_id": conversation_id,
            "research_run_id": research_run_id,
            "parent_session_id": parent_session_id,
            "resolved_question": rewrite.query,
            "query_rewrite": rewrite,
        }
        if rewrite.status == "needs_clarification":
            return self.repository.finish(AgentResponse(
                session_id=session_id,
                question=request.question,
                status="needs_input",
                direct_answer=rewrite.reason or "请明确本轮要研究的对象。",
                claims=[],
                evidence=[],
                unknowns=["追问上下文不明确，未执行检索或生成事实性回答"],
                tool_trace=[],
                coverage=AgentCoverage(scope="未执行检索"),
                limitations=["模型只用于查询改写；无法明确继承关系时必须由用户补充研究对象。"],
                errors=[],
                created_at=created_at,
                conversation_context=previous_context,
                **response_fields,
            ))
        planner = AgentPlanner(created_at, aliases)
        plan = planner.plan(rewrite.query)
        if (
            rewrite.inherit_time and previous_context is not None
            and previous_context.start_at and previous_context.end_at
            and plan.get("start_at") is None
        ):
            plan.update({
                "start_at": previous_context.start_at,
                "end_at": previous_context.end_at,
                "scope": f"{previous_context.time_scope}（继承上一轮）",
            })
        traces = []
        evidence = []
        claims = []
        unknowns = []
        limitations = []
        errors = []
        status = "missing"
        direct_answer = "未找到可支持回答的直接材料。"
        coverage = AgentCoverage(
            start_at=plan["start_at"],
            end_at=plan["end_at"],
            scope=plan["scope"],
        )

        def call(tool, arguments, function):
            if len(traces) >= self.max_tool_calls:
                raise AgentError("tool_budget_exceeded", "工具调用次数超过上限")
            if time.perf_counter() - started > self.max_seconds:
                raise AgentError("timeout", "Agent 执行时间超过上限")
            tool_started = time.perf_counter()
            try:
                result = function()
            except Exception as exc:
                code = getattr(exc, "code", None)
                detail = (
                    f"{tool}: {type(exc).__name__}: "
                    f"{code + ': ' if code else ''}{exc}"
                )
                trace = AgentToolTrace(
                    tool=tool,
                    arguments=arguments,
                    status="error",
                    latency_ms=round((time.perf_counter() - tool_started) * 1000),
                    error=detail,
                )
                traces.append(trace)
                self.repository.log(session_id, len(traces), trace)
                raise AgentError("tool_failed", detail) from exc
            result_ids = self._result_ids(result)
            trace = AgentToolTrace(
                tool=tool,
                arguments=arguments,
                status="available" if result_ids else "missing",
                latency_ms=round((time.perf_counter() - tool_started) * 1000),
                result_ids=result_ids,
            )
            traces.append(trace)
            self.repository.log(session_id, len(traces), trace)
            return result

        def add_event(detail, records):
            archive = event_evidence(detail)
            evidence.append(archive)
            claims.append(self._claim(
                f"事件档案《{detail.event.event_title}》包含 {len(detail.members)} 篇材料。",
                "fact",
                [archive.evidence_id],
                rule_id="event_member_count",
            ))
            for record in records:
                item = article_evidence(record)
                evidence.append(item)
                claims.append(self._claim(
                    f"《{record.title}》（{record.publisher}，{record.published_at.isoformat() if record.published_at else '时间未知'}）",
                    "source_statement",
                    [item.evidence_id],
                    quote=record.title,
                ))

        try:
            if plan.get("needs_input"):
                return self.repository.finish(AgentResponse(
                    session_id=session_id,
                    question=request.question,
                    status="needs_input",
                    direct_answer="请明确要查询的主题、事件或两条需要对比的 news_id。",
                    claims=[],
                    evidence=[],
                    unknowns=["缺少明确的研究对象或对比材料"],
                    tool_trace=traces,
                    coverage=coverage,
                    limitations=limitations,
                    errors=[],
                    created_at=created_at,
                    conversation_context=self._conversation_context(
                        plan, rewrite.query, [], previous_context, research_run_id
                    ),
                    **response_fields,
                ))
            intent = plan["intent"]
            if intent == "compare":
                left_id, right_id = plan["news_ids"]
                result = call("compare_news", {"left_id": left_id, "right_id": right_id},
                              lambda: self.tools.compare_news(left_id, right_id))
                left, right, metrics = result["left"], result["right"], result["metrics"]
                left_evidence, right_evidence = article_evidence(left), article_evidence(right)
                evidence.extend([left_evidence, right_evidence])
                comparison_text = (
                    f"两篇材料共享主题词 {len(metrics['shared_terms'])} 个；左侧独有数字 {len(metrics['left_only_numbers'])} 项，"
                    f"右侧独有数字 {len(metrics['right_only_numbers'])} 项；标题相似度 {metrics['title_similarity']:.3f}。"
                )
                claims.append(self._claim(
                    comparison_text,
                    "fact",
                    [left_evidence.evidence_id, right_evidence.evidence_id],
                    rule_id="comparison",
                ))
                direct_answer = comparison_text + " 可展开两篇报道查看具体内容。"
                status = "available"
            elif intent == "news_detail":
                record = call("get_news_detail", {"news_id": plan["news_id"]},
                              lambda: self.tools.get_news_detail(plan["news_id"]))
                item = article_evidence(record)
                evidence.append(item)
                claims.append(self._claim(
                    f"《{record.title}》（{record.publisher}，{record.published_at.isoformat() if record.published_at else '时间未知'}）",
                    "source_statement", [item.evidence_id], quote=record.title,
                ))
                direct_answer = f"已找到原始报道《{record.title}》，来源为{record.publisher}，可继续核对原文。"
                status = "available"
            elif intent == "event_detail":
                result = call("get_event_detail", {"event_id": plan["event_id"]},
                              lambda: self.tools.get_event_detail(plan["event_id"]))
                add_event(result["detail"], result["records"])
                direct_answer = f"事件《{result['detail'].event.event_title}》包含 {len(result['detail'].members)} 篇材料，时间线及原始链接如下。"
                status = "available"
            else:
                query = plan["query"]
                result = call("search_news", {
                    "query": query,
                    "start_at": plan["start_at"].isoformat() if plan["start_at"] else None,
                    "end_at": plan["end_at"].isoformat() if plan["end_at"] else None,
                    "top_k": min(request.top_k * 3, 10),
                }, lambda: self.tools.search_news(
                    query=query,
                    start_at=plan["start_at"],
                    end_at=plan["end_at"],
                    top_k=min(request.top_k * 3, 10),
                ))
                coverage.lexical_hit_count = result["lexical_hit_count"]
                coverage.max_semantic_score = result["max_semantic_score"]
                coverage.index_manifest_hash = result["manifest_hash"]
                coverage.index_current = result["snapshot_current"]
                coverage.index_created_at = result["snapshot_created_at"]
                if result["snapshot_current"] is False:
                    limitations.append(
                        "新闻清单已有更新，本次新闻证据来自最后一次成功索引快照；未把当前正文与旧向量混合。"
                    )
                    status = "partial"
                records = result["records"]
                required_terms = plan.get("required_terms", [])
                if required_terms:
                    records = [
                        record for record in records
                        if any(
                            alias.casefold() in f"{record.title}\n{record.content}".casefold()
                            for alias in required_terms
                        )
                    ]
                records = deduplicate_news_by_title(records)[:request.top_k]
                supported_news = bool(records) and (
                    result["browse"]
                    or (result["lexical_hit_count"] or 0) > 0
                    or (result["max_semantic_score"] or 0) >= 0.65
                )
                evidence_scope = (
                    "已保存新闻快照" if result["snapshot_current"] is False else "当前新闻库"
                )
                if required_terms and not records:
                    unknowns.append("指定主体在标题或 feed 摘要中没有直接命中，已排除其它语义近邻")
                    limitations.append("指定主体缺少直接材料时，不用泛词或其它公司报道代替。")
                event_matches = []
                if any(marker in request.question for marker in ["事件", "时间线", "后续"]):
                    event_matches = call("search_events", {"query": query, "limit": request.top_k},
                                         lambda: self.tools.search_events(query, request.top_k))
                    if event_matches:
                        detail_result = call(
                            "get_event_detail",
                            {"event_id": event_matches[0].event.event_id},
                            lambda: self.tools.get_event_detail(event_matches[0].event.event_id),
                        )
                        add_event(detail_result["detail"], detail_result["records"])
                        direct_answer = (
                            f"找到 {len(event_matches)} 个事件档案；首要事件为《{event_matches[0].event.event_title}》。"
                            "相关新闻和时间线如下。"
                        )
                        status = "available"
                    else:
                        unknowns.append("当前没有匹配的已复核事件档案")
                if supported_news and not event_matches:
                    for record in records:
                        item = article_evidence(record)
                        evidence.append(item)
                        claims.append(self._claim(
                            f"《{record.title}》（{record.publisher}，{record.published_at.isoformat() if record.published_at else '时间未知'}）",
                            "source_statement", [item.evidence_id], quote=record.title,
                        ))
                    if not event_matches:
                        direct_answer = (
                            f"在{plan['scope']}的{evidence_scope}内找到 {len(records)} 条相关新闻：\n"
                            + "\n".join(
                                f"{index}.《{record.title}》 · {record.publisher}"
                                for index, record in enumerate(records, 1)
                            )
                        )
                        status = "partial" if unknowns or not result["browse"] else "available"
                elif not event_matches:
                    unknowns.append("缺少可直接支持该问题的原始新闻或公告")
                    direct_answer = (
                        f"在{plan['scope']}的{evidence_scope}内没有找到相关新闻。"
                        "可以调整时间范围，或先在研究页采集该公司的近期新闻。"
                    )
                    status = "missing"
                if not supported_news and event_matches:
                    limitations.append("未找到可补充该事件的直接新闻证据，回答仅基于事件档案。")
                if result["lexical_hit_count"] == 0 and records and not event_matches:
                    limitations.append("本次没有精确词法命中；低分语义近邻未用于支持事实性回答。")
                if result["snapshot_current"] is False:
                    status = "partial"
            evidence = list({item.evidence_id: item for item in evidence}.values())
            claims = list({claim.claim_id: claim for claim in claims}.values())
            self._validate(claims, evidence)
            coverage.result_count = len(evidence)
            if unknowns and status == "available":
                status = "partial"
        except AgentError as exc:
            status = "error"
            detail = str(exc)
            if "index_stale" in detail:
                direct_answer = "新闻索引需要更新。请打开“财经新闻”，点击“仅重建新闻索引”，完成后重试。"
                unknowns.append("采集清单已经变化，需要先重建 BGE 新闻索引")
            elif "index_missing" in detail:
                direct_answer = "新闻索引尚未建立。请前往新闻中心构建索引后重试。"
                unknowns.append("缺少可用于正式检索的 BGE 新闻索引")
            elif "snapshot_record_missing" in detail:
                direct_answer = "历史索引缺少快照内嵌证据，未使用当前正文替代。请重建一次索引后重试。"
                unknowns.append("旧格式快照需要升级为包含原始证据的版本")
            else:
                direct_answer = "本次检索暂未完成。请检查模型与索引状态后重试，详细信息见执行记录。"
                unknowns.append("本次回答失败，请检查工具日志和缺失材料")
            claims = []
            errors.append(f"{exc.code}: {exc}")
        response = AgentResponse(
            session_id=session_id,
            question=request.question,
            status=status,
            direct_answer=direct_answer,
            claims=claims,
            evidence=evidence,
            unknowns=unknowns,
            tool_trace=traces,
            coverage=coverage,
            limitations=limitations,
            errors=errors,
            created_at=created_at,
            conversation_context=self._conversation_context(
                plan, rewrite.query, evidence, previous_context, research_run_id
            ),
            **response_fields,
        )
        return self.repository.finish(response)
