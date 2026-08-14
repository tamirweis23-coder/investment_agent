"""
מקור נתונים: Yahoo Finance, דרך הספרייה yfinance.
זהו wrapper רשמי-בפועל סביב ה-API הפנימי של יאהו (לא scraping גס של ה-HTML),
נותן מחירים, OHLCV, פונדמנטלס בסיסי, וחדשות (כולל תוכן שמקורו ב-Reuters).
"""

import yfinance as yf
import pandas as pd

import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
import config
from db import database


def get_price_history(ticker: str, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
    """מחזיר DataFrame עם עמודות Open/High/Low/Close/Volume."""
    cache_key = f"price_history:{ticker}:{period}:{interval}"
    cached = database.cache_get(cache_key, config.CACHE_TTL_HOURS["price_history"])
    if cached is not None:
        # קריטי: to_dict(orient="index") נשמר כ-{תאריך: {עמודה: ערך}}, אז חייבים לקרוא
        # בחזרה עם from_dict(orient="index") - שימוש רגיל ב-pd.DataFrame(cached) הופך את
        # זה (עמודות הופכות לשורות), מה שגרם לבאג "Time data 'Open' is not ISO8601 format".
        df = pd.DataFrame.from_dict(cached, orient="index")
        df.index = pd.to_datetime(df.index, format="ISO8601")
        return df

    tk = yf.Ticker(ticker)
    hist = tk.history(period=period, interval=interval)
    if hist.empty:
        raise ValueError(f"לא נמצאו נתוני מחיר עבור {ticker} - ודא שהטיקר תקין")

    # שמירה בקאש (ממירים אינדקס לסטרינג כדי שיהיה JSON-serializable)
    to_cache = hist.copy()
    to_cache.index = to_cache.index.astype(str)
    database.cache_set(cache_key, to_cache.to_dict(orient="index"))

    return hist


def get_fundamentals(ticker: str) -> dict:
    """מחזיר מדדים פונדמנטליים בסיסיים מ-yfinance (info dict)."""
    cache_key = f"fundamentals:{ticker}"
    cached = database.cache_get(cache_key, config.CACHE_TTL_HOURS["fundamentals"])
    if cached is not None:
        return cached

    tk = yf.Ticker(ticker)
    info = tk.info or {}

    result = {
        "ticker": ticker,
        "long_name": info.get("longName"),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "market_cap": info.get("marketCap"),
        "trailing_pe": info.get("trailingPE"),
        "forward_pe": info.get("forwardPE"),
        "price_to_book": info.get("priceToBook"),
        "profit_margins": info.get("profitMargins"),
        "operating_margins": info.get("operatingMargins"),
        "revenue_growth": info.get("revenueGrowth"),
        "earnings_growth": info.get("earningsGrowth"),
        "debt_to_equity": info.get("debtToEquity"),
        "free_cashflow": info.get("freeCashflow"),
        "total_debt": info.get("totalDebt"),
        "ebitda": info.get("ebitda"),
        "current_price": info.get("currentPrice") or info.get("regularMarketPrice"),
        "fifty_two_week_high": info.get("fiftyTwoWeekHigh"),
        "fifty_two_week_low": info.get("fiftyTwoWeekLow"),
        "beta": info.get("beta"),
    }

    database.cache_set(cache_key, result)
    return result


def get_yahoo_news(ticker: str, max_items: int = 10) -> list[dict]:
    """
    חדשות עבור הטיקר, כולל תוכן שמקורו לרוב ב-Reuters/AP שיאהו מארחת.
    מחזיר רק כותרת + מקור + קישור + זמן, לא את גוף הכתבה.
    """
    tk = yf.Ticker(ticker)
    raw_news = tk.news or []
    items = []
    for n in raw_news[:max_items]:
        content = n.get("content", n)  # מבנה ה-API של yfinance משתנה בין גרסאות
        items.append({
            "headline": content.get("title") or n.get("title"),
            "source": (content.get("provider") or {}).get("displayName") or n.get("publisher"),
            "link": (content.get("canonicalUrl") or {}).get("url") or n.get("link"),
            "published_at": content.get("pubDate") or n.get("providerPublishTime"),
        })
    return items
