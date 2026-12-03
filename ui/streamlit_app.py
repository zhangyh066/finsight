import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from ui.api_client import APIClientError, request


st.set_page_config(
    page_title="Financial Intelligence Platform",
    page_icon=None,
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    .stApp {background: #f7f8fa;}
    [data-testid="stSidebar"] {background: #111827;}
    [data-testid="stSidebar"] * {color: #e5e7eb;}
    [data-testid="stSidebar"] .stButton button {background: #1f2937; border: 1px solid #4b5563;}
    .block-container {max-width: 1240px; padding-top: 2.2rem; padding-bottom: 4rem;}
    h1, h2, h3 {color: #172033; letter-spacing: -0.02em;}
    .hero-title {font-size: 2.35rem; font-weight: 700; color: #172033; margin-bottom: .25rem;}
    .hero-subtitle {color: #64748b; font-size: 1rem; margin-bottom: 1.8rem;}
    .status-card {background: white; border: 1px solid #e5e7eb; border-radius: 12px; padding: 1rem 1.1rem; min-height: 112px;}
    .status-label {color: #64748b; font-size: .83rem;}
    .status-value {color: #172033; font-size: 1.35rem; font-weight: 650; margin: .35rem 0;}
    .status-source {color: #718096; font-size: .76rem;}
    .evidence-id {font-family: Consolas, monospace; font-size: .75rem; color: #64748b; word-break: break-all;}
    .boundary {background: #fff8eb; border-left: 4px solid #d97706; padding: .8rem 1rem; color: #754b12; border-radius: 4px;}
    .report-section {background: white; border: 1px solid #e5e7eb; border-radius: 12px; padding: 1rem 1.2rem; margin: .8rem 0;}
    #MainMenu {visibility: hidden;}
    [data-testid="stToolbar"] {visibility: hidden;}
    footer {visibility: hidden;}
</style>
""", unsafe_allow_html=True)

EVENT_TYPES = [
    "无", "信批违规", "资金账户风险", "高管负面", "涉嫌非法集资", "涉嫌欺诈",
    "实控人股东变更", "业绩下滑", "交易违规", "涉嫌传销", "非法吸收公众存款",
    "不能履职", "数据泄露",
]
STATUS_LABELS = {
    "available": "已接入",
    "partial": "部分可用",
    "missing": "资料缺失",
    "error": "连接异常",
    "needs_input": "需要补充输入",
}


def call_api(method, path, **kwargs):
    try:
        return request(method, path, **kwargs)
    except APIClientError as exc:
        st.error(str(exc))
        return None


@st.cache_data(ttl=10, show_spinner=False)
def health():
    return request("GET", "/api/health", timeout=12)


def init_state():
    defaults = {
        "selected_code": "300750",
        "selected_name": "宁德时代",
        "pending_profile": None,
        "profile_payload": None,
        "report_payload": None,
        "research_answer": None,
        "document_payload": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def resolve_and_select(query, key):
    payload = call_api("GET", "/api/companies/resolve", params={"q": query})
    if not payload:
        return
    if payload["status"] == "missing":
        st.info("EFDW 未找到可确认的企业，请检查输入。")
        return
    profile = payload.get("data")
    if not profile:
        st.info("没有返回企业候选。")
        return
    if payload["status"] == "partial":
        st.session_state.pending_profile = profile
        st.warning(f"候选：{profile['company_name']}（{profile['stock_code']}）。该结果需要人工确认。")
    else:
        st.session_state.selected_code = profile["stock_code"]
        st.session_state.selected_name = profile["company_name"]
        st.session_state.pending_profile = None
        st.session_state.profile_payload = None
        st.success(f"已选择 {profile['company_name']} · {profile['stock_code']}")


def confirmation(key):
    profile = st.session_state.pending_profile
    if not profile:
        return
    if st.button(
        f"确认使用 {profile['company_name']}（{profile['stock_code']}）",
        key=f"confirm-{key}",
    ):
        st.session_state.selected_code = profile["stock_code"]
        st.session_state.selected_name = profile["company_name"]
        st.session_state.pending_profile = None
        st.session_state.profile_payload = None
        st.rerun()


def search_box(key):
    with st.form(f"company-search-{key}"):
        query = st.text_input(
            "企业名称或六位股票代码",
            value=st.session_state.selected_code,
            placeholder="例如：300750 或 宁德时代",
        )
        submitted = st.form_submit_button("查询企业", type="primary")
    if submitted and query.strip():
        resolve_and_select(query.strip(), key)
    confirmation(key)


def status_cards(news_status="missing"):
    try:
        dependencies = health()["dependencies"]
        financial_status = STATUS_LABELS[dependencies["efdw"]["status"]]
        document_status = STATUS_LABELS[dependencies["mineru"]["status"]]
    except (APIClientError, KeyError):
        financial_status = "状态未知"
        document_status = "状态未知"
    cards = [
        ("财务数据", financial_status, "来自 EFDW · 真实年度面板"),
        ("新闻分析", "已录入" if news_status == "available" else "待输入", "FinCUGE · 仅分析有来源文本"),
        ("研究文献", document_status, "MinerU · 学术知识参考"),
        ("产业链", "暂未接入", "不展示未经验证关系"),
    ]
    for column, (label, value, source) in zip(st.columns(4), cards):
        column.markdown(
            f'<div class="status-card"><div class="status-label">{label}</div>'
            f'<div class="status-value">{value}</div><div class="status-source">{source}</div></div>',
            unsafe_allow_html=True,
        )


def published_iso(date_value, time_value):
    return datetime.combine(date_value, time_value).replace(
        tzinfo=ZoneInfo("Asia/Shanghai")
    ).isoformat()


def render_news_record(record, expanded=False):
    article = record["article"]
    analysis = record["analysis"]
    published = article["published_at"][:10] if article.get("published_at_precision") == "date" else article["published_at"]
    with st.container(border=True):
        st.markdown(f"**[{article['title']}]({article['url']})**")
        st.caption(
            f"{article['source']} · {published} · "
            f"{article['company_name']}（{article['stock_code']}）"
        )
        columns = st.columns(3)
        columns[0].metric("文本情绪", analysis["emotion"]["answer"], analysis["emotion"]["decision"])
        columns[1].metric("新闻分类", analysis["news_category"]["answer"], analysis["news_category"]["decision"])
        columns[2].metric("抽取主体", analysis["entity"]["answer"], analysis["entity"]["decision"])
        st.caption("情绪与分类只描述输入文本，不构成股票涨跌预测或投资建议。")
        with st.expander("原文与模型追踪", expanded=expanded):
            st.write(article["text"])
            st.json({
                task: {
                    "answer": result["answer"],
                    "confidence": result["confidence"],
                    "decision": result["decision"],
                    "decision_reason": result["decision_reason"],
                    "request_id": result["request_id"],
                    "adapter_version": result["adapter_version"],
                }
                for task, result in [
                    ("emotion", analysis["emotion"]),
                    ("newscat", analysis["news_category"]),
                    ("entity", analysis["entity"]),
                ]
            })


def news_input_form():
    st.markdown("### 录入并分析有来源新闻")
    st.caption("原文链接、来源与发布时间为必填。支持直接粘贴正文，或上传 UTF-8 编码的 TXT / Markdown。")
    with st.form("news-input", clear_on_submit=False):
        code = st.text_input("关联股票代码", value=st.session_state.selected_code, max_chars=6)
        title = st.text_input("新闻标题")
        source = st.text_input("来源媒体或发布机构")
        publisher = st.text_input("实际发布者（留空则同来源名称）")
        url = st.text_input("原文链接", placeholder="https://真实来源地址")
        source_type = st.selectbox("来源类型", [
            "company_official", "exchange_disclosure", "regulator", "financial_media",
            "industry_source", "judicial", "user_provided",
        ])
        rights_columns = st.columns(2)
        access_basis = rights_columns[0].selectbox("材料取得方式", [
            "user_supplied", "official_public", "authorized_api",
            "authorized_subscription", "other_documented",
        ])
        content_rights = rights_columns[1].selectbox("平台内容使用权限", ["full_text", "excerpt_only"])
        independence = st.selectbox("来源独立性", [
            "unknown", "self_disclosure", "primary", "independent_reporting", "reprint",
        ])
        verification_status = st.selectbox("核查状态", [
            "unverified", "metadata_verified", "original_checked", "cross_checked",
        ])
        with st.expander("来源组、核查与材料标识（可选）"):
            source_group_id = st.text_input("独立来源组 ID（确认后填写）")
            origin_publisher = st.text_input("首发机构（转载核查时填写）")
            syndication_of = st.text_input("首发材料 ID（可选）")
            verification_notes = st.text_area("人工核查依据", height=80)
            document_type = st.text_input("材料类型，如定期报告、监管措施、行业月报")
            document_id = st.text_input("公告编号（如有）")
            case_number = st.text_input("案号（如有）")
            reporting_period = st.text_input("报告期，如 2025 年度")
        st.caption("公开可访问不等于允许全文保存或转载；请只选择已确认的内容使用权限。")
        dates = st.columns(2)
        published_date = dates[0].date_input("发布日期")
        published_time = dates[1].time_input("发布时间", value=datetime.now().time().replace(microsecond=0))
        date_only = st.checkbox("来源仅提供发布日期（不推断具体时刻）", value=True)
        event_type = st.selectbox("主体抽取事件类型；普通新闻选“无”", EVENT_TYPES)
        text = st.text_area("粘贴新闻正文（上传文件时可留空）", height=180)
        uploaded = st.file_uploader("或上传 TXT / Markdown", type=["txt", "md", "markdown"])
        submitted = st.form_submit_button("调用 FinCUGE 分析并保存", type="primary")
    if not submitted:
        return
    if not all([code, title, source, url]) or (not text.strip() and uploaded is None):
        st.error("请填写完整来源信息，并提供粘贴正文或上传文件。")
        return
    metadata = {
        "stock_code": code,
        "title": title,
        "source": source,
        "published_at": published_iso(published_date, published_time),
        "published_at_precision": "date" if date_only else "datetime",
        "url": url,
        "event_type": event_type,
        "source_name": source,
        "source_type": source_type,
        "publisher": publisher or source,
        "original_url": url,
        "access_basis": access_basis,
        "content_rights": content_rights,
        "source_independence": independence,
        "verification_status": verification_status,
        "verification_notes": verification_notes or None,
        "source_group_id": source_group_id or None,
        "origin_publisher": origin_publisher or None,
        "syndication_of": syndication_of or None,
        "document_type": document_type or None,
        "document_id": document_id or None,
        "case_number": case_number or None,
        "reporting_period": reporting_period or None,
    }
    with st.spinner("FinCUGE 正在串行执行情绪、分类和主体抽取…"):
        if uploaded is not None:
            payload = call_api(
                "POST",
                "/api/materials/upload",
                timeout=180,
                data=metadata,
                files={"file": (uploaded.name, uploaded.getvalue(), uploaded.type or "text/plain")},
            )
        else:
            payload = call_api(
                "POST",
                "/api/materials/analyze",
                timeout=180,
                json={**metadata, "text": text},
            )
    if payload:
        st.success(f"分析已保存，trace_id={payload['trace_id']}")
        render_news_record(payload["data"], expanded=True)


def render_source_coverage(stock_code):
    st.markdown("### 数据来源覆盖")
    payload = call_api("GET", f"/api/source-coverage/{stock_code}")
    if not payload:
        st.warning("来源覆盖统计不可用，未生成覆盖率或偏差判断。")
        return
    coverage = payload["data"]
    if payload["status"] == "missing":
        st.info("尚无有效材料，无法评估来源覆盖。")
        return
    if coverage["sample_status"] == "insufficient":
        st.warning("当前样本不足，以下仅展示原始计数，不评估整体舆情、经营情况或来源代表性。")
    columns = st.columns(5)
    columns[0].metric("有效材料", coverage["valid_material_count"])
    columns[1].metric("不同事件", coverage["distinct_event_count"])
    columns[2].metric("独立来源组", coverage["concentration"]["independent_source_group_count"])
    duplicate_rate = coverage["event_duplicate_rate"]
    columns[3].metric("事件重复率", "数据不足" if duplicate_rate is None else f"{duplicate_rate:.1%}")
    completeness = coverage["evidence_completeness_rate"]
    columns[4].metric("核心元数据与文本完整率", "数据不足" if completeness is None else f"{completeness:.1%}")

    left, right = st.columns([3, 2])
    source_rows = [{
        "来源类型": item["source_type"],
        "材料数": item["material_count"],
        "事件数": item["event_count"],
    } for item in coverage["source_types"]]
    left.markdown("**来源类型分布（原始计数）**")
    left.dataframe(pd.DataFrame(source_rows), use_container_width=True, hide_index=True, height=285)
    concentration = coverage["concentration"]
    right.markdown("**来源独立性与集中度**")
    right.write(f"单一来源事件：{concentration['single_source_event_count']}")
    right.write(f"多来源组事件：{concentration['multi_source_event_count']}")
    right.write(f"来源组未确认材料：{concentration['unknown_source_group_material_count']}")
    right.write(f"最大来源组占比：{'数据不足' if concentration['max_source_group_share'] is None else format(concentration['max_source_group_share'], '.1%')}")
    right.write(f"HHI：{'数据不足' if concentration['hhi'] is None else concentration['hhi']}")
    right.caption(concentration["reason"])

    time_coverage = coverage["time_coverage"]
    st.caption(
        f"材料时间范围：{time_coverage['earliest_published_at']} 至 {time_coverage['latest_published_at']}；"
        f"涉及 {time_coverage['publication_day_count']} 个发布日期。无材料日期不等于无事件。"
    )
    sentiment = coverage["sentiment"]
    st.markdown("**FinCUGE 文本情绪原始计数**")
    sentiment_columns = st.columns([1, 3])
    sentiment_columns[0].metric("文本样本", sentiment["sample_count"])
    if sentiment["distribution"]:
        sentiment_columns[1].dataframe(pd.DataFrame(sentiment["distribution"]), use_container_width=True, hide_index=True)
    else:
        sentiment_columns[1].info("无可分析文本。")
    st.caption("情绪仅描述输入文本；样本不足时不推断整体舆情。候选事件 "
               f"{coverage['candidate_event_count']} 个，待核查 {coverage['needs_review_event_count']} 个，"
               f"无效材料 {coverage['invalid_material_count']} 条。")
    if coverage["invalid_materials"]:
        with st.expander("未纳入统计的材料"):
            st.dataframe(pd.DataFrame(coverage["invalid_materials"]), use_container_width=True, hide_index=True)
    with st.expander("统计口径与限制"):
        for limitation in coverage["limitations"]:
            st.markdown(f"- {limitation}")


def market_page():
    st.markdown('<div class="hero-title">金融情报首页</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="hero-subtitle">真实财务 · 有来源新闻 · 离线研究文献 · 可审计证据</div>',
        unsafe_allow_html=True,
    )
    search_box("market")
    news_payload = call_api("GET", "/api/news")
    news_status = news_payload["status"] if news_payload else "error"
    st.markdown(f"## {st.session_state.selected_name}")
    st.caption(f"{st.session_state.selected_code} · 深交所 · cn_share:{st.session_state.selected_code}")
    status_cards(news_status)
    render_source_coverage(st.session_state.selected_code)
    st.markdown("### 已录入新闻与单项模型分析")
    if not news_payload:
        st.warning("无法读取新闻记录，未展示新闻或模型分析。")
    elif not news_payload["data"]:
        st.info("尚未录入有来源新闻。当前没有实时新闻源，不生成市场热点或新闻分析。")
    else:
        for record in news_payload["data"]:
            render_news_record(record)
    with st.expander("新闻输入与 FinCUGE 分析", expanded=news_status != "available"):
        news_input_form()


def load_profile():
    code = st.session_state.selected_code
    payload = call_api("GET", f"/api/companies/{code}/profile", timeout=30)
    if payload:
        st.session_state.profile_payload = payload
        st.session_state.selected_name = payload["company"]["company_name"]


def company_page():
    st.title("企业画像")
    st.caption("财务数值仅来自 EFDW；NULL 不按 0 处理；新闻分析仅来自已录入文本。")
    search_box("company")
    if st.button("加载企业画像", type="primary"):
        load_profile()
    payload = st.session_state.profile_payload
    if not payload:
        st.info("点击“加载企业画像”读取当前企业的 EFDW 原始面板。")
        return
    profile = payload["company"]
    panel = payload["data"]["panel"]
    st.markdown(f"## {profile['company_name']}")
    st.caption(f"{profile['stock_code']} · {profile['industry_category']} · 上市日期 {profile['list_date']}")
    news_payload = call_api("GET", "/api/news", params={"stock_code": profile["stock_code"]})
    status_cards(news_payload["status"] if news_payload else "error")
    st.markdown("### 核心财务趋势")
    if not panel:
        st.warning("EFDW 未返回该企业财务面板。")
    else:
        rows = [{"year": row["year"], **row["values"]} for row in panel]
        frame = pd.DataFrame(rows).set_index("year")
        frame.index = frame.index.astype(str)
        monetary = [column for column in ["revenue", "net_income", "ocf"] if column in frame]
        ratios = [column for column in ["roe", "roa", "leverage"] if column in frame]
        if monetary:
            st.markdown("**营业收入、净利润与经营现金流（元）**")
            st.line_chart(frame[monetary])
        if ratios:
            st.markdown("**ROE、ROA 与资产负债率（原始 ratio）**")
            st.line_chart(frame[ratios])
        columns = [column for column in [
            "revenue", "net_income", "roe", "roa", "leverage", "current_ratio", "ocf", "altman_risk"
        ] if column in frame]
        display = frame[columns].copy()
        formats = {
            column: "{:,.2f}" for column in ["revenue", "net_income", "ocf"] if column in display
        }
        formats.update({column: "{:.8f}" for column in ["roe", "roa", "leverage", "current_ratio"] if column in display})
        st.dataframe(display.style.format(formats, na_rep="NULL"), use_container_width=True)
        for limitation in payload["limitations"]:
            st.caption(limitation)
        with st.expander("完整 EFDW 面板与单位"):
            st.json({"panel": panel, "source": "EFDW", "company_id": profile["company_id"]})
    st.markdown("### 企业相关已录入新闻")
    if news_payload and news_payload["data"]:
        for record in news_payload["data"]:
            render_news_record(record)
    else:
        st.info("该企业暂无已录入新闻，不生成近期经营事件或情绪结论。")


def render_claim_group(title, claims):
    if not claims:
        return
    st.markdown(f"**{title}**")
    for claim in claims:
        with st.container(border=True):
            st.markdown(f"**{claim['subject']} · {claim['predicate']}**")
            if claim.get("value") is not None:
                value = f"{claim['value']} {claim.get('unit') or ''}".strip()
                st.write(value)
            meta = [f"claim_id={claim['claim_id']}"]
            if claim.get("period"):
                meta.append(f"period={claim['period']}")
            meta.append(f"support={claim['support_status']}")
            st.caption(" · ".join(meta))
            if claim["evidence_ids"]:
                st.code("\n".join(claim["evidence_ids"]), language=None)
            for limitation in claim.get("limitations", []):
                st.caption(f"边界：{limitation}")


def render_research_answer():
    payload = st.session_state.research_answer
    if not payload:
        return
    answer = payload["data"]
    st.markdown("### 研究回答")
    columns = st.columns(4)
    columns[0].metric("状态", STATUS_LABELS.get(payload["status"], payload["status"]))
    columns[1].metric("实际证据", len(payload["evidence"]))
    columns[2].metric("类型化结论", len(payload["claims"]))
    columns[3].metric("冲突", len(answer["conflicts"]))
    st.caption(f"trace_id={payload['trace_id']}")
    st.markdown(answer["direct_answer"])
    if payload.get("source_coverage") and payload["source_coverage"]["sample_status"] == "insufficient":
        st.caption("来源覆盖样本不足；该提示不替代具体 EFDW 事实的校验结果。")
    render_claim_group("事实（EFDW 原值）", answer["facts"])
    render_claim_group("来源陈述（不代表事实已独立证实）", answer["source_statements"])
    render_claim_group("确定性计算 / 推断（非因果）", answer["inferences"])
    render_claim_group("冲突证据", answer["conflicts"])
    render_claim_group("未知与缺失材料", answer["unknowns"])
    if payload["errors"]:
        st.error("部分工具执行失败")
        st.dataframe(pd.DataFrame(payload["errors"]), use_container_width=True, hide_index=True)
    with st.expander("工具轨迹与实际证据"):
        st.dataframe(pd.DataFrame(payload["tool_trace"]), use_container_width=True, hide_index=True)
        st.dataframe(pd.DataFrame([{
            "evidence_id": item["evidence_id"],
            "kind": item["kind"],
            "source": item["source"],
            "period": item["period"],
        } for item in payload["evidence"]]), use_container_width=True, hide_index=True)
        for limitation in payload["limitations"]:
            st.caption(limitation)
    st.download_button(
        "下载研究回答与证据 JSON",
        data=json.dumps(payload, ensure_ascii=False, indent=2),
        file_name=f"research_answer_{payload['company']['stock_code'] if payload.get('company') else 'needs_input'}.json",
        mime="application/json",
    )


def research_question_form():
    st.markdown("## Research Intelligence Agent")
    st.caption("确定性问题路由 · 固定证据子图 · 最多一次补充检索 · 不调用外部 LLM")
    with st.form("research-question-form"):
        question = st.text_area(
            "企业研究问题",
            value="宁德时代2025年营收和净利润如何变化？",
            height=100,
        )
        company = st.text_input("企业名称或代码", value=st.session_state.selected_code, key="agent-company")
        source_filter = st.multiselect(
            "来源类型筛选（留空表示不额外限制）",
            [
                "company_official", "exchange_disclosure", "regulator", "financial_media",
                "industry_source", "judicial", "user_provided",
            ],
        )
        use_period = st.checkbox("指定年份区间")
        if use_period:
            years = st.columns(2)
            period_start = years[0].number_input("起始年份", min_value=1990, max_value=2100, value=2024)
            period_end = years[1].number_input("结束年份", min_value=1990, max_value=2100, value=2025)
        else:
            period_start = None
            period_end = None
        top_k = st.slider("MinerU 文献片段数", min_value=1, max_value=8, value=3)
        submitted = st.form_submit_button("基于证据回答问题", type="primary")
    if submitted:
        if not question.strip() or not company.strip():
            st.error("请输入研究问题和企业名称或代码。")
            return
        with st.spinner("正在执行确定性证据计划、校验结论与引用…"):
            payload = call_api(
                "POST",
                "/api/research/ask",
                timeout=240,
                json={
                    "question": question,
                    "company_query": company,
                    "period_start": period_start,
                    "period_end": period_end,
                    "source_types": source_filter or None,
                    "top_k": top_k,
                },
            )
        if payload:
            st.session_state.research_answer = payload
    render_research_answer()


def research_page():
    st.title("AI 研究助手")
    st.markdown(
        '<div class="boundary">Agent 只执行固定工具流并组织证据，不创造金融事实。'
        '报告默认使用 evidence_template，不调用外部 LLM。</div>',
        unsafe_allow_html=True,
    )
    research_question_form()
    st.divider()
    with st.form("research-form"):
        query = st.text_input("企业名称或代码", value=st.session_state.selected_code)
        document_query = st.text_input(
            "研究知识检索问题（可选）",
            placeholder="留空则检索企业财务分析、盈利能力与偿债能力研究方法",
        )
        top_k = st.slider("文献片段数量", min_value=1, max_value=8, value=3)
        submitted = st.form_submit_button("生成企业研究报告", type="primary")
    if submitted and query.strip():
        with st.spinner("正在执行固定证据工作流，MinerU 首次加载可能需要数十秒…"):
            payload = call_api(
                "POST",
                "/api/research/report",
                timeout=240,
                json={
                    "query": query,
                    "top_k": top_k,
                    "document_query": document_query or None,
                },
            )
        if payload:
            st.session_state.report_payload = payload
            st.session_state.selected_code = payload["company"]["stock_code"]
            st.session_state.selected_name = payload["company"]["company_name"]
    payload = st.session_state.report_payload
    if not payload:
        st.info("基于当前可用的真实财务、已输入新闻及可检索文献生成；缺失部分会明确标记。")
        return
    report = payload["data"]
    st.markdown(f"## {report['company']['company_name']}研究报告")
    columns = st.columns(4)
    columns[0].metric("报告状态", STATUS_LABELS.get(report["status"], report["status"]))
    columns[1].metric("生成模式", report["mode"])
    columns[2].metric("有效证据", len(report["evidence"]))
    columns[3].metric("引用校验错误", sum(error["code"] in {"unknown_citation", "citation_mismatch"} for error in report["errors"]))
    st.caption(f"trace_id={report['trace_id']} · report_id={report['report_id']} · generated_at={report['generated_at']}")
    if report.get("source_coverage") and report["source_coverage"]["sample_status"] == "insufficient":
        st.warning("来源覆盖样本不足：报告只描述已录入材料，不评估企业整体经营代表性或整体舆情。")
    st.download_button(
        "下载完整报告与证据 JSON",
        data=json.dumps(payload, ensure_ascii=False, indent=2),
        file_name=f"research_report_{report['company']['stock_code']}.json",
        mime="application/json",
    )
    with st.expander("固定工具调用轨迹", expanded=True):
        st.dataframe(pd.DataFrame(report["tool_trace"]), use_container_width=True, hide_index=True)
    report_sections = report.get("analysis_sections") or report["sections"]
    for section in report_sections:
        with st.container(border=True):
            title_columns = st.columns([5, 1])
            title_columns[0].markdown(f"### {section['title']}")
            title_columns[1].caption(STATUS_LABELS.get(section["status"], section["status"]))
            st.markdown(section["content"])
    if report["errors"]:
        st.markdown("### 执行错误")
        st.dataframe(pd.DataFrame(report["errors"]), use_container_width=True, hide_index=True)
    with st.expander("证据追踪"):
        evidence = report["evidence"]
        if report.get("evidence_audit"):
            audit = report["evidence_audit"]
            st.markdown("**证据分层与引用审计**")
            audit_columns = st.columns(5)
            audit_columns[0].metric("证据项", audit["total_evidence_count"])
            audit_columns[1].metric("唯一 ID", audit["unique_evidence_id_count"])
            audit_columns[2].metric("正文引用次数", audit["primary_citation_occurrences"])
            audit_columns[3].metric("正文引用 ID", audit["primary_unique_cited_id_count"])
            audit_columns[4].metric("未引用附件", audit["uncited_evidence_count"])
            st.caption("模型分析、学术参考和派生统计不是独立企业事实；重复引用不等于重复证据。")
            st.dataframe(pd.DataFrame([{
                "证据类型": kind,
                "数量": count,
            } for kind, count in audit["by_kind"].items()]), use_container_width=True, hide_index=True)
        kinds = sorted({item["kind"] for item in evidence})
        selected_kind = st.selectbox("证据类型", ["全部", *kinds])
        filtered = [item for item in evidence if selected_kind == "全部" or item["kind"] == selected_kind]
        st.dataframe(pd.DataFrame([{
            "evidence_id": item["evidence_id"],
            "source": item["source"],
            "title": item["title"],
            "period": item["period"],
            "status": item["status"],
        } for item in filtered]), use_container_width=True, hide_index=True)
        selected_id = st.selectbox("查看单条证据", [item["evidence_id"] for item in filtered])
        selected = next(item for item in filtered if item["evidence_id"] == selected_id)
        st.json(selected)


def documents_page():
    st.title("文档知识库")
    st.markdown(
        '<div class="boundary">当前索引为 13 篇金融学术文献、2,636 个检索块。'
        '这里提供金融概念与研究方法参考，不是宁德时代公告库，不调用生成 API。</div>',
        unsafe_allow_html=True,
    )
    with st.form("document-search"):
        query = st.text_input("检索问题", value="金融科技对银行流动性创造的影响")
        top_k = st.slider("返回片段数", min_value=1, max_value=10, value=3)
        submitted = st.form_submit_button("检索现有离线索引", type="primary")
    if submitted and query.strip():
        with st.spinner("正在 MinerU 独立 Python 环境中加载索引并检索…"):
            payload = call_api(
                "POST",
                "/api/documents/search",
                timeout=180,
                json={"query": query, "top_k": top_k},
            )
        if payload:
            st.session_state.document_payload = payload
    payload = st.session_state.document_payload
    if not payload:
        st.info("输入金融概念、指标或研究方法问题，检索结果将附文献名、章节、片段和得分。")
        return
    documents = payload["data"]
    st.caption(f"状态：{STATUS_LABELS.get(payload['status'], payload['status'])} · trace_id={payload['trace_id']}")
    if not documents:
        st.warning("现有索引没有返回可用片段，未生成回答或引用。")
        return
    for document in documents:
        with st.container(border=True):
            st.markdown(f"### 《{document['doc_name']}》")
            st.caption(
                f"{document['heading'] or '未标注章节'} · chunk_id={document['chunk_id']} · "
                f"检索分={document['retrieval_score']:.6f} · {document['recall_sources']}"
            )
            st.write(document["excerpt"])
            st.markdown(
                f'<div class="evidence-id">document:{document["document_id"]}<br>'
                f'{document["source_locator"]}</div>',
                unsafe_allow_html=True,
            )


init_state()
with st.sidebar:
    st.markdown("## Financial Intelligence")
    st.caption("证据驱动金融情报 MVP")
    page = st.radio(
        "导航",
        ["市场首页", "企业画像", "AI 研究助手", "文档知识库"],
        label_visibility="collapsed",
    )
    st.divider()
    st.caption(f"当前企业：{st.session_state.selected_name} · {st.session_state.selected_code}")
    try:
        health_payload = health()
        st.markdown(f"**平台状态：{STATUS_LABELS.get(health_payload['status'], health_payload['status'])}**")
        for name, dependency in health_payload["dependencies"].items():
            st.caption(f"{name.upper()} · {STATUS_LABELS.get(dependency['status'], dependency['status'])}")
    except APIClientError:
        st.error("平台 API 未连接")

if page == "市场首页":
    market_page()
elif page == "企业画像":
    company_page()
elif page == "AI 研究助手":
    research_page()
else:
    documents_page()
