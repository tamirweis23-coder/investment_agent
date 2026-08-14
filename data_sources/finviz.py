"""
מקור נתונים: Finviz, דרך הספרייה finvizfinance (עוטפת את עמוד הסקרינר/הסטוק בצורה סבירה).
שימושי בעיקר להשוואת מכפילים מול הענף ולאיתותים טכניים מהירים.

הערה: אין ל-Finviz API רשמי - הספרייה עושה parsing לעמוד ה-HTML הציבורי.
לשימוש אישי בתדירות נמוכה (פעם ביום לכל טיקר) זה סביר, אבל אל תריץ בתדירות גבוהה
כדי לא להיחסם.
"""

from finvizfinance.quote import finvizfinance
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
import config
from db import database


def get_finviz_snapshot(ticker: str) -> dict:
    cache_key = f"finviz:{ticker}"
    cached = database.cache_get(cache_key, config.CACHE_TTL_HOURS["fundamentals"])
    if cached is not None:
        return cached

    try:
        stock = finvizfinance(ticker)
        fundament = stock.ticker_fundament()
    except Exception as e:
        return {"error": str(e)}

    # finvizfinance מחזיר dict גדול עם עשרות שדות - שולפים את הרלוונטיים
    keys_of_interest = [
        "P/E", "Forward P/E", "PEG", "P/S", "P/B", "P/FCF",
        "EPS next Y", "EPS next 5Y", "Sales past 5Y",
        "ROE", "ROI", "ROA", "Debt/Eq", "Current Ratio",
        "Gross Margin", "Oper. Margin", "Profit Margin",
        "RSI (14)", "SMA20", "SMA50", "SMA200",
        "52W High", "52W Low", "Rel Volume", "Avg Volume",
        "Short Float", "Target Price", "Recom",
    ]
    result = {k: fundament.get(k) for k in keys_of_interest if k in fundament}
    result["ticker"] = ticker

    database.cache_set(cache_key, result)
    return result
