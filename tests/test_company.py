from app.schemas import DataStatus
from app.services.company_resolver import CompanyResolver
from app.services.evidence import financial_evidence


RAW_COMPANY = {
    "stkcd": "300750",
    "company_name": "宁德时代",
    "industry_code": "C",
    "industry_category": "制造业",
    "list_date": "2018-06-11",
    "panel": [
        {
            "year": 2025,
            "revenue": 423701834000.0,
            "roe": 0.1945988123473417,
            "revenue_growth": None,
            "asset_growth": 0.0,
            "altman_risk": "灰色区",
        }
    ],
}


class FakeEFDW:
    def __init__(self):
        self.calls = []

    def get_company(self, stock_code):
        self.calls.append(("get_company", stock_code))
        return RAW_COMPANY

    def resolve_name(self, name):
        self.calls.append(("resolve_name", name))
        return {
            "raw_name": name,
            "stkcd": "300750",
            "match_type": "Current Exact Match",
            "score": 1.0,
        }


def test_name_resolution_uses_efdw_and_preserves_raw_values():
    adapter = FakeEFDW()
    result = CompanyResolver(adapter).resolve("宁德时代")

    assert result.profile.company_id == "cn_share:300750"
    assert result.profile.resolution.match_type == "Current Exact Match"
    assert result.panel[0].values["revenue"] == RAW_COMPANY["panel"][0]["revenue"]
    assert result.panel[0].values["roe"] == RAW_COMPANY["panel"][0]["roe"]
    assert result.panel[0].values["revenue_growth"] is None
    assert result.panel[0].values["asset_growth"] == 0.0
    assert result.panel[0].values["altman_risk"] == "灰色区"
    assert result.panel[0].units["revenue"] == "元"
    assert adapter.calls == [("resolve_name", "宁德时代"), ("get_company", "300750")]


def test_stock_code_goes_directly_to_verified_company_query():
    adapter = FakeEFDW()
    result = CompanyResolver(adapter).resolve("300750")

    assert result.profile.company_name == "宁德时代"
    assert adapter.calls == [("get_company", "300750")]


def test_financial_evidence_distinguishes_null_and_zero():
    panel = CompanyResolver(FakeEFDW()).get("300750").panel
    evidence = {item.evidence_id: item for item in financial_evidence(panel)}

    missing = evidence["efdw:300750:2025:revenue_growth"]
    zero = evidence["efdw:300750:2025:asset_growth"]
    assert missing.status == DataStatus.missing
    assert missing.value is None
    assert zero.status == DataStatus.available
    assert zero.value == 0.0
