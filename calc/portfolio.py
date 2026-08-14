"""
ניהול סיכונים ברמת תיק - עובד עכשיו מול תיק ספציפי (עם התקרות הנגזרות מפרופיל
הסיכון שלו), לא מול קונפיגורציה גלובלית אחת.

החלטה חשובה שהתקבלה: ריכוזיות/קורלציה גבוהה לא מצמצמת את גודל הפוזיציה המומלץ -
ההמלצה תמיד לפי מלוא ציון הביטחון. ריכוזיות מוצגת רק כהערת אזהרה טקסטואלית לצד
ההמלצה, לא כגורם שמקטין אותה.
"""

import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import pandas as pd
import numpy as np

from db import database
from data_sources import yahoo
from calc import risk_profile


def current_portfolio_value(holdings: list[dict], current_prices: dict[str, float]) -> float:
    total = 0.0
    for h in holdings:
        price = current_prices.get(h["ticker"], h["avg_cost"])
        total += h["shares"] * price
    return total


def portfolio_value_over_time(holdings: list[dict], period: str = "5y"):
    """
    שווי התיק לאורך זמן, בהנחה שכמות היחידות הנוכחית של כל אחזקה הוחזקה לאורך כל
    התקופה - קירוב, לא ביצועים מדויקים (אין לנו תאריכי רכישה היסטוריים בפועל, רק
    כמות נוכחית). מיועד למגמה כללית בגרף, לא למספר מדויק.
    מחזיר pandas Series (אינדקס = תאריך, ערך = שווי מצטבר), או Series ריק אם אין אחזקות.
    """
    import pandas as pd

    if not holdings:
        return pd.Series(dtype=float)

    combined = None
    for h in holdings:
        try:
            hist = yahoo.get_price_history(h["ticker"], period=period)
        except Exception:
            continue
        series = hist["Close"] * h["shares"]
        combined = series if combined is None else combined.add(series, fill_value=0)

    return combined if combined is not None else pd.Series(dtype=float)


def sector_exposure_of_holdings(holdings: list[dict], current_prices: dict[str, float]) -> dict[str, float]:
    """
    אחוז מהסקטור מתוך מה שכבר מוחזק בפועל (לא מכלל ההון המוגדר לתיק) - תמיד מסתכם ל-100%
    (בכפוף לעיגול). מיועד לתצוגת "מה מרכיב את התיק שלי" - לא לחישובי ריכוזיות/גודל פוזיציה
    (לזה יש את sector_exposure למעלה, שמתחשב במזומן לא מושקע בכוונה).
    """
    total = current_portfolio_value(holdings, current_prices)
    if total <= 0:
        return {}
    exposure = {}
    for h in holdings:
        sector = h.get("sector") or "לא מסווג"
        price = current_prices.get(h["ticker"], h["avg_cost"])
        value = h["shares"] * price
        exposure[sector] = exposure.get(sector, 0) + value
    return {sector: round((value / total) * 100, 1) for sector, value in exposure.items()}


def sector_exposure(holdings: list[dict], current_prices: dict[str, float], total_capital: float) -> dict[str, float]:
    """אחוז מהתיק שמוקצה לכל סקטור, ביחס לכלל ההון שהוגדר לתיק (לא רק סכום האחזקות
    הרשומות) - כך שמזומן פנוי לא הושקע עדיין משתקף נכון באחוזים."""
    if total_capital <= 0:
        return {}
    exposure = {}
    for h in holdings:
        sector = h.get("sector") or "לא מסווג"
        price = current_prices.get(h["ticker"], h["avg_cost"])
        value = h["shares"] * price
        exposure[sector] = exposure.get(sector, 0) + value
    return {sector: round((value / total_capital) * 100, 1) for sector, value in exposure.items()}


def suggested_position_size(confidence_score: float, ticker_sector: str, holdings: list[dict],
                              current_prices: dict[str, float], portfolio: dict) -> dict:
    """
    ממליץ על גודל פוזיציה, לפי ציון הביטחון בלבד, בתוך תקרת MAX_POSITION_PCT הנגזרת
    מפרופיל הסיכון של התיק. ריכוזיות סקטוריאלית קיימת מוצגת כאזהרה נפרדת, לא מצמצמת
    את הפוזיציה עצמה (כך הוחלט - פוטנציאל רווח גובר על ריכוזיות).
    """
    limits = risk_profile.derive_limits(portfolio["risk_score"] or 6)
    max_position_pct = limits["max_position_pct"]
    max_sector_pct = limits["max_sector_pct"]

    if confidence_score < 50:
        return {
            "recommended_position_pct": 0.0,
            "recommended_position_amount": 0,
            "reason": "ציון הביטחון נמוך מדי לפתיחת פוזיציה חדשה",
            "sector_concentration_warning": None,
        }

    confidence_scaling = (confidence_score - 50) / 50
    final_pct = round(max_position_pct * confidence_scaling, 2)

    current_sector_pct = sector_exposure(holdings, current_prices, portfolio["total_capital"]).get(ticker_sector, 0.0)
    warning = None
    if current_sector_pct + final_pct > max_sector_pct:
        warning = (f"שים לב: החשיפה הקיימת לסקטור '{ticker_sector}' כבר {current_sector_pct}% מהתיק, "
                    f"ופוזיציה נוספת בגודל הזה תעביר את התקרה המומלצת ({max_sector_pct}%) - ההמלצה "
                    f"עדיין ניתנת במלואה כי פוטנציאל הרווח נשקל כגורם מכריע, אבל זו אזהרת ריכוזיות אמיתית.")

    return {
        "recommended_position_pct": final_pct,
        "recommended_position_amount": round(portfolio["total_capital"] * final_pct / 100),
        "reason": "לפי ציון הביטחון של הסוכן, בתוך תקרת הפוזיציה המקסימלית של התיק",
        "sector_concentration_warning": warning,
    }


def correlation_check(new_ticker: str, holdings: list[dict], portfolio: dict, lookback_days: int = 126) -> list[dict]:
    """בודק קורלציה בין הטיקר החדש לבין כל אחזקה קיימת, מול הסף הנגזר מפרופיל הסיכון של התיק."""
    if not holdings:
        return []
    limits = risk_profile.derive_limits(portfolio["risk_score"] or 6)
    threshold = limits["correlation_threshold"]

    tickers = [h["ticker"] for h in holdings if h["ticker"] != new_ticker]
    if not tickers:
        return []

    warnings = []
    try:
        new_prices = yahoo.get_price_history(new_ticker, period="6mo")["Close"]
        new_returns = np.log(new_prices / new_prices.shift(1)).dropna()
    except Exception:
        return []

    for existing_ticker in tickers:
        try:
            existing_prices = yahoo.get_price_history(existing_ticker, period="6mo")["Close"]
            existing_returns = np.log(existing_prices / existing_prices.shift(1)).dropna()
            aligned = pd.concat([new_returns, existing_returns], axis=1, join="inner")
            aligned.columns = ["new", "existing"]
            corr = aligned["new"].corr(aligned["existing"])
            if corr is not None and corr >= threshold:
                warnings.append({"ticker": existing_ticker, "correlation": round(float(corr), 2)})
        except Exception:
            continue

    return sorted(warnings, key=lambda w: w["correlation"], reverse=True)


def build_portfolio_risk_context(ticker: str, ticker_sector: str, confidence_score: float,
                                   portfolio_id: int) -> dict:
    """
    פונקציית הריכוז - מרכיבה את כל בדיקות הסיכון ברמת התיק הספציפי הזה, לכדי context
    אחד שמוזן להצגה. אם אין תיק פעיל (portfolio_id=None), מחזיר structure ריק.
    """
    if portfolio_id is None:
        return {"has_active_portfolio": False}

    portfolio = database.get_portfolio(portfolio_id)
    if portfolio is None:
        return {"has_active_portfolio": False}

    holdings = database.get_holdings(portfolio_id)
    current_prices = {}
    for h in holdings:
        try:
            hist = yahoo.get_price_history(h["ticker"], period="5d")
            current_prices[h["ticker"]] = float(hist["Close"].iloc[-1])
        except Exception:
            continue

    position_sizing = suggested_position_size(confidence_score, ticker_sector, holdings, current_prices, portfolio)
    correlations = correlation_check(ticker, holdings, portfolio)
    sectors = sector_exposure(holdings, current_prices, portfolio["total_capital"])

    return {
        "has_active_portfolio": True,
        "portfolio_name": portfolio["name"],
        "position_sizing_recommendation": position_sizing,
        "high_correlation_warnings": correlations,
        "current_sector_exposure_pct": sectors,
    }
