"""
מקור נתונים: SEC EDGAR (רשמי, חינמי, ללא הגבלת קצב משמעותית).
דורש User-Agent מזוהה לפי מדיניות ה-SEC - ראה config.SEC_USER_AGENT.

Docs: https://www.sec.gov/edgar/sec-api-documentation
"""

import requests
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
import config
from db import database

_HEADERS = {"User-Agent": config.SEC_USER_AGENT}

_TICKER_MAP_URL = "https://www.sec.gov/files/company_tickers.json"
_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"


def _get_ticker_to_cik_map() -> dict:
    cache_key = "sec:ticker_cik_map"
    cached = database.cache_get(cache_key, ttl_hours=24 * 30)  # ממופה לעיתים רחוקות
    if cached is not None:
        return cached
    resp = requests.get(_TICKER_MAP_URL, headers=_HEADERS, timeout=15)
    resp.raise_for_status()
    raw = resp.json()
    mapping = {v["ticker"].upper(): v["cik_str"] for v in raw.values()}
    database.cache_set(cache_key, mapping)
    return mapping


def get_cik(ticker: str) -> int | None:
    mapping = _get_ticker_to_cik_map()
    return mapping.get(ticker.upper())


def get_company_facts(ticker: str) -> dict | None:
    """מחזיר את כל ה-XBRL facts הגולמיים של החברה (מכיל היסטוריית כל הדוחות)."""
    cik = get_cik(ticker)
    if cik is None:
        return None  # ייתכן שזו לא חברה אמריקאית ציבורית / לא נמצאה

    cache_key = f"sec_facts:{ticker}"
    cached = database.cache_get(cache_key, config.CACHE_TTL_HOURS["sec_facts"])
    if cached is not None:
        return cached

    url = _FACTS_URL.format(cik=cik)
    resp = requests.get(url, headers=_HEADERS, timeout=15)
    if resp.status_code != 200:
        return None
    facts = resp.json()
    database.cache_set(cache_key, facts)
    return facts


def extract_key_metrics(facts: dict) -> dict:
    """
    מחלץ מתוך ה-XBRL הגולמי (מבנה מסורבל) כמה מדדים שימושיים:
    הכנסות, EBITDA (מקורב), חוב נטו, תזרים מזומנים חופשי - 3 השנים האחרונות.
    זהו חילוץ דטרמיניסטי בקוד - לא LLM - בדיוק כמו שדיברנו שצריך.
    """
    if not facts:
        return {}

    gaap = facts.get("facts", {}).get("us-gaap", {})

    def latest_annual_values(tag: str, n: int = 3):
        node = gaap.get(tag)
        if not node:
            return []
        units = node.get("units", {}).get("USD", [])
        annual = [u for u in units if u.get("form") == "10-K"]
        annual_sorted = sorted(annual, key=lambda u: u.get("end", ""), reverse=True)
        seen_years = set()
        out = []
        for u in annual_sorted:
            year = u.get("end", "")[:4]
            if year in seen_years:
                continue
            seen_years.add(year)
            out.append({"year": year, "value": u.get("val")})
            if len(out) >= n:
                break
        return out

    return {
        "revenue_3yr": latest_annual_values("Revenues") or latest_annual_values("RevenueFromContractWithCustomerExcludingAssessedTax"),
        "net_income_3yr": latest_annual_values("NetIncomeLoss"),
        "operating_cashflow_3yr": latest_annual_values("NetCashProvidedByUsedInOperatingActivities"),
        "total_debt_3yr": latest_annual_values("LongTermDebt") or latest_annual_values("LongTermDebtNoncurrent"),
        "capex_3yr": latest_annual_values("PaymentsToAcquirePropertyPlantAndEquipment"),
    }
