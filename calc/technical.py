"""
מנוע חישוב טכני דטרמיניסטי.
כל האינדיקטורים מחושבים כאן בקוד - ה-LLM רק מקבל את התוצאות המוכנות
ומסביר/מפרש אותן, לא מחשב אותן בעצמו. זו בדיוק הנקודה הקריטית מהמסמך המקורי.
"""

import pandas as pd
import numpy as np


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(window=period, min_periods=period).mean()
    avg_loss = loss.rolling(window=period, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    histogram = macd_line - signal_line
    return pd.DataFrame({"macd": macd_line, "signal": signal_line, "histogram": histogram})


def moving_averages(close: pd.Series, windows=(50, 200)) -> dict:
    return {f"sma_{w}": close.rolling(window=w, min_periods=w).mean().iloc[-1] for w in windows}


def trend_regime(close: pd.Series) -> str:
    """קביעה פשוטה של רג'ים לפי מיקום המחיר ביחס לממוצעים נעים."""
    mas = moving_averages(close)
    price = close.iloc[-1]
    sma50 = mas.get("sma_50")
    sma200 = mas.get("sma_200")
    if sma50 is None or sma200 is None or pd.isna(sma50) or pd.isna(sma200):
        return "Insufficient_Data"
    if price > sma50 > sma200:
        return "Strong_Uptrend"
    if price > sma200 and price < sma50:
        return "Weak_Uptrend"
    if price < sma50 < sma200:
        return "Downtrend"
    return "Sideways"


def support_resistance(df: pd.DataFrame, lookback: int = 60, n_levels: int = 3) -> dict:
    """
    שיטה פשוטה למציאת רמות תמיכה/התנגדות: שיאים ושפלים מקומיים ב-lookback הימים האחרונים.
    זו לא שיטה "חכמה" - היא היוריסטיקה בסיסית שנותנת נקודת פתיחה סבירה, לא תחזית מדויקת.
    """
    window = df.tail(lookback)
    highs = window["High"].nlargest(n_levels).round(2).tolist()
    lows = window["Low"].nsmallest(n_levels).round(2).tolist()
    return {"resistance": sorted(set(highs), reverse=True), "support": sorted(set(lows))}


def realized_volatility_annualized(close: pd.Series, period: int = 252) -> float:
    log_returns = np.log(close / close.shift(1)).dropna()
    daily_vol = log_returns.tail(period).std()
    return float(daily_vol * np.sqrt(252))


def return_autocorrelation(close: pd.Series, lag: int = 1, period: int = 252) -> float:
    log_returns = np.log(close / close.shift(1)).dropna().tail(period)
    return float(log_returns.autocorr(lag=lag))


def full_technical_snapshot(df: pd.DataFrame) -> dict:
    """מריץ את כל החישובים ומחזיר סנאפשוט אחד - זה מה שמוזן לפרומפט."""
    close = df["Close"]
    macd_df = macd(close)
    return {
        "rsi_14": round(float(rsi(close).iloc[-1]), 2) if not pd.isna(rsi(close).iloc[-1]) else None,
        "macd_signal": _macd_signal_label(macd_df),
        "moving_averages": {k: (round(float(v), 2) if not pd.isna(v) else None) for k, v in moving_averages(close).items()},
        "trend_regime": trend_regime(close),
        "support_resistance": support_resistance(df),
        "realized_volatility_annualized": round(realized_volatility_annualized(close), 4),
        "return_autocorrelation_lag1": round(return_autocorrelation(close), 4),
        "current_price": round(float(close.iloc[-1]), 2),
    }


def long_term_return_stats(df: pd.DataFrame) -> dict:
    """
    תשואה שנתית ממוצעת (CAGR) על פני כל התקופה שנמשכה, ויציבות התשואה השנתית
    (סטיית תקן בין שנים) - לתיקים בינוניים/ארוכי טווח, שלא צריכים "להתרגש" מ-RSI
    השבוע אלא לדעת אם החברה הייתה יציבה ומניבה לאורך זמן.
    """
    close = df["Close"]
    n_years = (df.index[-1] - df.index[0]).days / 365.25
    if n_years < 0.5 or close.iloc[0] <= 0:
        return {"years_measured": round(n_years, 1), "annualized_return_pct": None, "yearly_return_stability": None}

    total_return = (close.iloc[-1] / close.iloc[0]) - 1
    cagr = (1 + total_return) ** (1 / n_years) - 1

    yearly = close.resample("YE").last().pct_change().dropna()
    stability = float(yearly.std()) if len(yearly) >= 2 else None

    return {
        "years_measured": round(n_years, 1),
        "annualized_return_pct": round(cagr * 100, 2),
        "yearly_return_stability": round(stability, 4) if stability is not None else None,
    }


def _macd_signal_label(macd_df: pd.DataFrame) -> str:
    if len(macd_df) < 2:
        return "Neutral"
    last, prev = macd_df.iloc[-1], macd_df.iloc[-2]
    if prev["macd"] < prev["signal"] and last["macd"] > last["signal"]:
        return "Bullish_Crossover"
    if prev["macd"] > prev["signal"] and last["macd"] < last["signal"]:
        return "Bearish_Crossover"
    return "Neutral"
