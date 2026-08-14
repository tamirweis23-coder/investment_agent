"""
חישוב שחיקת תנודתיות (Volatility Drag) בתעודות סל ממונפות.
מיישם את הנוסחה מהמסמך המקורי:

    decay ≈ 0.5 * (L^2 - L) * variance * time_horizon

עם התאמה לפי אוטוקורלציה של תשואות נכס הבסיס:
    אוטוקורלציה חיובית (> 0.15)  -> מנטרלת חלק מהשחיקה (decay מותאם כלפי מטה)
    אוטוקורלציה שלילית (< -0.10) -> מחמירה את השחיקה (decay מותאם כלפי מעלה)

כל החישוב כאן דטרמיניסטי בפייתון - לא מוזן ל-LLM לחישוב, רק התוצאה מוזנת כקונטקסט.
"""


def volatility_drag_estimate(
    leverage: float,
    annualized_volatility: float,
    time_horizon_years: float,
    return_autocorrelation: float = 0.0,
) -> dict:
    variance = annualized_volatility ** 2
    raw_decay = 0.5 * (leverage ** 2 - leverage) * variance * time_horizon_years

    adjustment_factor = 1.0
    if return_autocorrelation > 0.15:
        adjustment_factor = 0.7  # נטרול חלקי של השחיקה
    elif return_autocorrelation < -0.10:
        adjustment_factor = 1.3  # החמרה

    adjusted_decay = raw_decay * adjustment_factor

    return {
        "leverage_factor": leverage,
        "annualized_volatility_pct": round(annualized_volatility * 100, 2),
        "time_horizon_years": time_horizon_years,
        "return_autocorrelation": return_autocorrelation,
        "raw_estimated_decay_pct": round(raw_decay * 100, 2),
        "adjusted_estimated_decay_pct": round(adjusted_decay * 100, 2),
    }


def holding_suitability(trend_regime: str, adjusted_decay_pct: float, leverage: float) -> str:
    """
    כלל בטיחות קשיח: לא ממליצים על החזקה בינונית/ארוכת טווח
    בתעודות ממונפות כשהשוק בצד (Sideways) והשחיקה הצפויה משמעותית.
    """
    if leverage < 2:
        return "Tactical_Short_Term"
    if trend_regime == "Sideways" and adjusted_decay_pct > 5:
        return "Structural_Unsuitable"
    if trend_regime in ("Strong_Uptrend",) and adjusted_decay_pct < 3:
        return "Tactical_Short_Term"
    return "Day_Trade_Only"
