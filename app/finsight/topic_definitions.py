from app.finsight.models import TopicDefinition


TOPIC_VERSION = "topic-alias-v1"
TOPIC_DEFINITIONS = (
    TopicDefinition(
        topic_id="artificial_intelligence",
        canonical_name="人工智能",
        aliases=["人工智能", "AI", "算力", "大模型", "机器学习", "国产GPU", "AI芯片", "智能算力"],
        topic_type="technology",
        match_version=TOPIC_VERSION,
    ),
    TopicDefinition(
        topic_id="semiconductor",
        canonical_name="半导体与芯片",
        aliases=["半导体", "芯片", "集成电路", "晶圆", "GPU"],
        topic_type="industry",
        match_version=TOPIC_VERSION,
    ),
    TopicDefinition(
        topic_id="monetary_policy",
        canonical_name="货币政策与金融监管",
        aliases=["货币政策", "央行", "中国人民银行", "存款准备金率", "降准", "降息", "利率", "再贷款", "金融监管", "证监会"],
        topic_type="policy",
        match_version=TOPIC_VERSION,
    ),
    TopicDefinition(
        topic_id="fiscal_policy",
        canonical_name="财政政策",
        aliases=["财政政策", "财政赤字", "专项债", "国债", "税收优惠", "财政补贴", "税费"],
        topic_type="policy",
        match_version=TOPIC_VERSION,
    ),
    TopicDefinition(
        topic_id="capital_market",
        canonical_name="股票与资本市场",
        aliases=["A股", "上市公司", "股票", "股市", "回购", "增持", "IPO", "证券", "基金", "债券"],
        topic_type="market",
        match_version=TOPIC_VERSION,
    ),
    TopicDefinition(
        topic_id="macro_economy",
        canonical_name="宏观经济",
        aliases=["宏观经济", "国民经济", "GDP", "CPI", "PPI", "PMI", "就业", "失业率", "固定资产投资", "社会消费品零售总额", "工业增加值"],
        topic_type="macro",
        match_version=TOPIC_VERSION,
    ),
    TopicDefinition(
        topic_id="industry_economy",
        canonical_name="产业经济",
        aliases=["产业", "制造业", "工业", "新能源汽车", "动力电池", "光伏", "房地产", "能源", "产能", "供应链"],
        topic_type="industry",
        match_version=TOPIC_VERSION,
    ),
    TopicDefinition(
        topic_id="international_trade",
        canonical_name="国际经济与贸易",
        aliases=["国际贸易", "进出口", "出口", "进口", "关税", "汇率", "外贸", "全球经济"],
        topic_type="international",
        match_version=TOPIC_VERSION,
    ),
    TopicDefinition(
        topic_id="company_news",
        canonical_name="公司与企业经营",
        aliases=["公司", "企业", "营收", "净利润", "业绩", "年报", "公告", "董事长", "股东"],
        topic_type="company",
        match_version=TOPIC_VERSION,
    ),
)
TOPIC_BY_ID = {topic.topic_id: topic for topic in TOPIC_DEFINITIONS}
