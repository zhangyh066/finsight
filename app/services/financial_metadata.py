METRIC_LABELS = {
    "assets": "总资产",
    "debt": "总负债",
    "equity": "所有者权益",
    "revenue": "营业收入",
    "net_income": "净利润",
    "ocf": "经营活动现金流净额",
    "firm_size": "企业规模（总资产自然对数）",
    "leverage": "资产负债率",
    "roa": "总资产收益率（ROA）",
    "roe": "净资产收益率（ROE）",
    "net_margin": "销售净利率",
    "operating_margin": "营业利润率",
    "gross_margin": "销售毛利率",
    "revenue_growth": "营业收入增长率",
    "asset_growth": "总资产增长率",
    "current_ratio": "流动比率",
    "quick_ratio": "速动比率",
    "interest_coverage": "利息保障倍数",
    "total_asset_turnover": "总资产周转率",
    "inventory_turnover": "存货周转率",
    "receivables_turnover": "应收账款周转率",
    "cash_conversion_cycle": "现金转换周期",
    "ocf_to_assets": "经营现金流/总资产",
    "tobin_q": "托宾 Q",
    "equity_multiplier": "权益乘数",
    "dupont_roe": "杜邦 ROE",
    "altman_z": "Altman Z 值",
    "altman_risk": "Altman 风险分区",
}

MONETARY_METRICS = {"assets", "debt", "equity", "revenue", "net_income", "ocf"}
RATIO_METRICS = {
    "leverage",
    "roa",
    "roe",
    "net_margin",
    "operating_margin",
    "gross_margin",
    "revenue_growth",
    "asset_growth",
    "ocf_to_assets",
}
TURNOVER_METRICS = {
    "total_asset_turnover",
    "inventory_turnover",
    "receivables_turnover",
}


def metric_unit(metric: str) -> str:
    if metric in MONETARY_METRICS:
        return "元"
    if metric in RATIO_METRICS or metric == "dupont_roe":
        return "ratio"
    if metric == "firm_size":
        return "ln(元)"
    if metric in TURNOVER_METRICS:
        return "次"
    if metric == "cash_conversion_cycle":
        return "天"
    if metric == "altman_z":
        return "score"
    if metric == "altman_risk":
        return "category"
    if metric == "tobin_q":
        return "ratio"
    return "ratio"
