"""
מעקב ביצועים בפועל - הפער הכי חשוב שזיהינו בביקורת הראשונית על המסמך המקורי:
בלי זה, ציוני הביטחון של הסוכן הם "ניחוש שנשמע רציני". המודול הזה משווה כל המלצת עבר
מול המחיר בפועל היום, לגמרי דטרמיניסטי בפייתון - לא LLM.
"""

import json
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from db import database
from data_sources import yahoo

# המלצות "כיווניות" בלבד ניתנות להערכה כ"נכון/לא נכון" - Hold הוא נייטרלי ולא מוערך ככישלון/הצלחה
_BULLISH = {"Strong_Buy", "Tactical_Buy"}
_BEARISH = {"Avoid", "Short"}


def evaluate_single_recommendation(row: dict) -> dict | None:
    """
    מחזיר הערכה למלצה בודדת: כיוון נכון או לא, לפי שינוי המחיר בפועל מאז הריצה ועד היום.
    מחזיר None אם אין מספיק מידע (למשל Hold, או שהמחיר ההיסטורי חסר).
    """
    full_report = json.loads(row["full_report_json"])
    ticker = row["ticker"]
    recommendation = row["final_recommendation"]

    price_at_analysis = full_report.get("raw_data", {}).get("technical_snapshot", {}).get("current_price")
    if price_at_analysis is None or recommendation not in (_BULLISH | _BEARISH):
        return None

    try:
        recent = yahoo.get_price_history(ticker, period="5d")
        current_price = float(recent["Close"].iloc[-1])
    except Exception:
        return None

    pct_change = round(((current_price - price_at_analysis) / price_at_analysis) * 100, 2)
    direction_correct = (pct_change > 0) if recommendation in _BULLISH else (pct_change < 0)

    return {
        "ticker": ticker,
        "run_at": row["run_at"],
        "recommendation": recommendation,
        "confidence_score": row["confidence_score"],
        "price_at_analysis": price_at_analysis,
        "current_price": current_price,
        "pct_change": pct_change,
        "direction_correct": direction_correct,
    }


def build_performance_summary(portfolio_id: int, min_age_days: int = 14) -> dict:
    """
    מריץ הערכה על כל ההמלצות הכיווניות ששויכו לתיק הזה ועברו לפחות min_age_days ימים.
    נספרות רק המלצות שבאמת נשמרו לתיק ספציפי - לא כל בדיקה אקראית שלא שויכה לשום תיק.
    """
    rows = database.get_analyses_older_than(min_age_days, portfolio_id=portfolio_id)
    evaluations = [e for r in rows if (e := evaluate_single_recommendation(r)) is not None]

    if not evaluations:
        return {
            "total_evaluated": 0,
            "note": f"אין עדיין מספיק המלצות כיווניות בנות {min_age_days}+ ימים כדי להעריך ביצועים.",
        }

    total = len(evaluations)
    correct = sum(1 for e in evaluations if e["direction_correct"])
    overall_hit_rate = round((correct / total) * 100, 1)

    by_type = {}
    for rec_type in _BULLISH | _BEARISH:
        subset = [e for e in evaluations if e["recommendation"] == rec_type]
        if subset:
            hits = sum(1 for e in subset if e["direction_correct"])
            by_type[rec_type] = {"count": len(subset), "hit_rate_pct": round((hits / len(subset)) * 100, 1)}

    # כיול: מחלקים לשתי קבוצות ביטחון (מעל/מתחת לחציון) ובודקים אם הקבוצה הבטוחה יותר אכן צדקה יותר
    confidences = sorted(e["confidence_score"] for e in evaluations if e["confidence_score"] is not None)
    calibration_note = None
    if len(confidences) >= 6:
        median_conf = confidences[len(confidences) // 2]
        high_conf = [e for e in evaluations if (e["confidence_score"] or 0) >= median_conf]
        low_conf = [e for e in evaluations if (e["confidence_score"] or 0) < median_conf]
        if high_conf and low_conf:
            high_hit = round(sum(1 for e in high_conf if e["direction_correct"]) / len(high_conf) * 100, 1)
            low_hit = round(sum(1 for e in low_conf if e["direction_correct"]) / len(low_conf) * 100, 1)
            calibration_note = {"high_confidence_hit_rate_pct": high_hit, "low_confidence_hit_rate_pct": low_hit,
                                 "well_calibrated": high_hit >= low_hit}

    return {
        "total_evaluated": total,
        "overall_hit_rate_pct": overall_hit_rate,
        "by_recommendation_type": by_type,
        "calibration": calibration_note,
        "evaluations": evaluations,
    }


def simple_summary_sentence(summary: dict) -> str:
    """משפט אחד בעברית פשוטה, בלי מונחים - מה שביקשת שיהיה בכל פלט סופי."""
    if summary.get("total_evaluated", 0) == 0:
        return summary.get("note", "אין עדיין מספיק נתונים כדי לדעת אם המערכת צודקת בדרך כלל.")

    hit_rate = summary["overall_hit_rate_pct"]
    total = summary["total_evaluated"]
    if hit_rate >= 65:
        tone = "זה סימן טוב - המערכת צדקה ברוב המקרים עד כה"
    elif hit_rate >= 50:
        tone = "זה בערך כמו הטלת מטבע - יש עוד מקום לשיפור"
    else:
        tone = "זה סימן שכדאי להתייחס להמלצות בזהירות רבה יותר בינתיים"

    return f"מתוך {total} המלצות שנבדקו מול המחיר בפועל, {hit_rate}% מהן היו בכיוון הנכון. {tone}."
