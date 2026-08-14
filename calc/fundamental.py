"""
חישובי יחסים פונדמנטליים דטרמיניסטיים, משלב את נתוני yfinance ו-SEC EDGAR.
"""


def cagr(values: list[dict]) -> float | None:
    """values: רשימת {"year": ..., "value": ...} ממוינת מהחדש לישן. מחזיר CAGR תלת-שנתי."""
    if len(values) < 2:
        return None
    newest = values[0]["value"]
    oldest = values[-1]["value"]
    years = len(values) - 1
    if not oldest or oldest <= 0 or not newest:
        return None
    return round(((newest / oldest) ** (1 / years) - 1) * 100, 2)


def fcf_conversion_rate(operating_cashflow: list[dict], capex: list[dict], net_income: list[dict]) -> float | None:
    """FCF = תזרים תפעולי - capex. יחס ההמרה = FCF / רווח נקי."""
    if not operating_cashflow or not capex or not net_income:
        return None
    ocf = operating_cashflow[0]["value"]
    cx = capex[0]["value"] or 0
    ni = net_income[0]["value"]
    if not ni or ni == 0:
        return None
    fcf = ocf - abs(cx)
    return round((fcf / ni) * 100, 2)


def net_debt_to_ebitda(total_debt: float, cash: float, ebitda: float) -> float | None:
    if not ebitda or ebitda == 0:
        return None
    net_debt = (total_debt or 0) - (cash or 0)
    return round(net_debt / ebitda, 2)


def build_fundamental_metrics(yahoo_data: dict, sec_metrics: dict) -> dict:
    """מאחד נתוני yfinance + SEC לכדי סט מדדים אחד עקבי, מוכן להזנה לפרומפט."""
    revenue_cagr = cagr(sec_metrics.get("revenue_3yr", []))
    fcf_rate = fcf_conversion_rate(
        sec_metrics.get("operating_cashflow_3yr", []),
        sec_metrics.get("capex_3yr", []),
        sec_metrics.get("net_income_3yr", []),
    )

    return {
        "ticker": yahoo_data.get("ticker"),
        "trailing_pe": yahoo_data.get("trailing_pe"),
        "forward_pe": yahoo_data.get("forward_pe"),
        "price_to_book": yahoo_data.get("price_to_book"),
        "revenue_growth_3yr_cagr_pct": revenue_cagr,
        "operating_margin": yahoo_data.get("operating_margins"),
        "profit_margin": yahoo_data.get("profit_margins"),
        "fcf_conversion_rate_pct": fcf_rate,
        "net_debt_to_ebitda": net_debt_to_ebitda(
            yahoo_data.get("total_debt"), 0, yahoo_data.get("ebitda")
        ),
        "beta": yahoo_data.get("beta"),
    }
