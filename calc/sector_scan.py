"""
גילוי הזדמנויות: דירוג סקטורים לפי מומנטום, ואיתור מניות חזקות בתוך הסקטורים
המובילים. תומך בשני שווקים נפרדים - ארה"ב (US) ות"א (TA) - לעולם לא מעורבבים
יחד (מטבעות שונים). כל החישוב כאן דטרמיניסטי - לא LLM.
"""

import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import config
from data_sources import yahoo


def _period_return_pct(ticker: str, period: str) -> float | None:
    try:
        hist = yahoo.get_price_history(ticker, period=period)
        if hist.empty or len(hist) < 2:
            return None
        start_price = float(hist["Close"].iloc[0])
        end_price = float(hist["Close"].iloc[-1])
        if start_price == 0:
            return None
        return round(((end_price - start_price) / start_price) * 100, 2)
    except Exception:
        return None


def rank_sectors(market: str = "US", period: str = "1y", top_n: int = 5) -> list[dict]:
    """
    מדרג סקטורים לפי מומנטום מחיר.
    שוק ארה"ב: לפי תשואת תעודת הסל הסקטוריאלית הרשמית (SPDR) - מדד ישיר ונקי.
    שוק ת"א: אין ETF סקטוריאלי רשמי נקי, אז מדרגים לפי תשואה ממוצעת של המניות
    המייצגות בכל קבוצה (config.SECTOR_UNIVERSE_TA).
    """
    results = []
    if market == "US":
        for etf, sector_hebrew in config.SECTOR_ETFS_US.items():
            ret = _period_return_pct(etf, period)
            if ret is not None:
                results.append({"key": etf, "sector_hebrew": sector_hebrew, "return_pct": ret})
    elif market == "TA":
        for sector_hebrew in config.SECTOR_GROUPS_TA:
            universe = config.SECTOR_UNIVERSE_TA.get(sector_hebrew, [])
            returns = [r for t in universe if (r := _period_return_pct(t, period)) is not None]
            if returns:
                avg_return = round(sum(returns) / len(returns), 2)
                results.append({"key": sector_hebrew, "sector_hebrew": sector_hebrew, "return_pct": avg_return})
    else:
        raise ValueError(f"שוק לא מוכר: {market} (אפשרויות: 'US' או 'TA')")

    results.sort(key=lambda r: r["return_pct"], reverse=True)
    return results[:top_n]


def top_stocks_in_sector(market: str, sector_key: str, period: str = "1y", top_n: int = 2) -> list[dict]:
    """מתוך יקום המניות של הסקטור הזה, מחזיר את top_n עם התשואה הגבוהה ביותר בתקופה."""
    if market == "US":
        universe = config.SECTOR_UNIVERSE_US.get(sector_key, [])
    elif market == "TA":
        universe = config.SECTOR_UNIVERSE_TA.get(sector_key, [])
    else:
        raise ValueError(f"שוק לא מוכר: {market}")

    results = []
    for ticker in universe:
        ret = _period_return_pct(ticker, period)
        if ret is not None:
            results.append({"ticker": ticker, "return_pct": ret})
    results.sort(key=lambda r: r["return_pct"], reverse=True)
    return results[:top_n]


def discover_candidates(market: str = "US", period: str = "1y", top_sectors: int = 5,
                          stocks_per_sector: int = 2) -> dict:
    """שלב הגילוי המלא: מדרג סקטורים, ואז מאתר את המניות החזקות בתוך כל סקטור מוביל."""
    sector_ranking = rank_sectors(market=market, period=period, top_n=top_sectors)
    candidates = []
    for sector in sector_ranking:
        stocks = top_stocks_in_sector(market, sector["key"], period=period, top_n=stocks_per_sector)
        for s in stocks:
            candidates.append({
                "ticker": s["ticker"],
                "sector_hebrew": sector["sector_hebrew"],
                "sector_return_pct": sector["return_pct"],
                "stock_return_pct": s["return_pct"],
            })
    return {"sector_ranking": sector_ranking, "candidates": candidates, "period": period, "market": market}
