from typing import Any

from app.adapters.efdw_client import EFDWAdapter
from app.adapters.errors import AdapterError
from app.schemas import (
    CompanyProfile,
    CompanyResolution,
    FinancialMetrics,
)
from app.services.financial_metadata import metric_unit


class CompanyFinancialData:
    def __init__(self, profile: CompanyProfile, panel: list[FinancialMetrics]):
        self.profile = profile
        self.panel = panel


class CompanyResolver:
    def __init__(self, adapter: EFDWAdapter):
        self.adapter = adapter

    def resolve(self, query: str) -> CompanyFinancialData | None:
        query = query.strip()
        if query.isdigit() and len(query) == 6:
            raw = self.adapter.get_company(query)
            resolution = CompanyResolution(
                match_type="Stock Code",
                score=1.0,
                raw_name=query,
            )
            return self._map_company(raw, resolution)

        match = self.adapter.resolve_name(query)
        stock_code = str(match.get("stkcd", ""))
        if len(stock_code) != 6 or not stock_code.isdigit():
            return None
        resolution = CompanyResolution(
            match_type=str(match.get("match_type", "Unknown")),
            score=float(match.get("score", 0)),
            raw_name=str(match.get("raw_name", query)),
        )
        raw = self.adapter.get_company(stock_code)
        return self._map_company(raw, resolution)

    def get(self, stock_code: str) -> CompanyFinancialData:
        raw = self.adapter.get_company(stock_code)
        resolution = CompanyResolution(
            match_type="Stock Code",
            score=1.0,
            raw_name=stock_code,
        )
        return self._map_company(raw, resolution)

    @staticmethod
    def _map_company(raw: dict[str, Any], resolution: CompanyResolution) -> CompanyFinancialData:
        stock_code = str(raw.get("stkcd", ""))
        if len(stock_code) != 6 or not stock_code.isdigit():
            raise AdapterError("EFDW", "invalid_response", "EFDW 公司响应缺少有效股票代码")
        company_id = f"cn_share:{stock_code}"
        profile = CompanyProfile(
            company_id=company_id,
            stock_code=stock_code,
            company_name=str(raw["company_name"]),
            industry_code=raw.get("industry_code"),
            industry_category=raw.get("industry_category"),
            list_date=raw.get("list_date"),
            resolution=resolution,
            source_locator=f"EFDW GET /api/company/{stock_code}",
        )
        panel = []
        for row in raw.get("panel", []):
            year = int(row["year"])
            values = {key: value for key, value in row.items() if key != "year"}
            panel.append(FinancialMetrics(
                company_id=company_id,
                stock_code=stock_code,
                year=year,
                values=values,
                units={key: metric_unit(key) for key in values},
                source_locator=f"dws.firm_year_panel/stkcd={stock_code}/year={year}",
            ))
        return CompanyFinancialData(profile, panel)
