"""
מנוע פרופיל הסיכון - שאלון קצר שממנו נגזרות אוטומטית כל תקרות ניהול הסיכון
(גודל פוזיציה, ריכוזיות סקטוריאלית, סף אזהרת קורלציה) לכל תיק בנפרד.

הרעיון: במקום כמה "פרופילים" קבועים מראש, כל תשובה מקבלת ניקוד 1-3, הסכום
(3 עד 9) נכנס לנוסחה ליניארית שממפה אותו לטווח הערכים בפועל. כך כל שילוב
תשובות עתידי (גם אם הפרופיל ישתנה עם הזמן) מתורגם אוטומטית, בלי הגדרה ידנית
של כל מקרה אפשרי.
"""

RISK_QUESTIONS = [
    {
        "key": "goal",
        "question": "מהי המטרה העיקרית של ההשקעות שלך?",
        "options": [
            {"label": "שימור הון עם צמיחה מתונה וסיכון מוגבל", "score": 1},
            {"label": "שילוב צמיחה ויציבות, טקטי מדי פעם", "score": 2},
            {"label": "צמיחת הון לטווח ארוך", "score": 3},
        ],
    },
    {
        "key": "reaction_to_drawdown",
        "question": "איך היית מגיב לירידה של 20% בתיק תוך חודש?",
        "options": [
            {"label": "מוכר חלק כדי לצמצם הפסד", "score": 1},
            {"label": "לא נוגע, זה חלק מהמשחק", "score": 2},
            {"label": "דווקא קונה עוד כי המחיר ירד", "score": 3},
        ],
    },
    {
        "key": "concentration_preference",
        "question": "כמה מרוכז אתה מוכן שהתיק יהיה?",
        "options": [
            {"label": "מפוזר מאוד - הרבה פוזיציות קטנות", "score": 1},
            {"label": "מאוזן - כמה עשרות אחוזים מקסימום בכל פוזיציה", "score": 2},
            {"label": "מרוכז - מוכן להחזיק הרבה במניות בודדות שבהן יש לי ביטחון גבוה", "score": 3},
        ],
    },
]

_MIN_SCORE = len(RISK_QUESTIONS) * 1  # 3
_MAX_SCORE = len(RISK_QUESTIONS) * 3  # 9

# טווחי היעד: (ערך בניקוד מינימלי 3, ערך בניקוד מקסימלי 9) - אינטרפולציה ליניארית ביניהם
_RANGES = {
    "max_position_pct": (5.0, 20.0),
    "max_sector_pct": (15.0, 40.0),
    "correlation_threshold": (0.65, 0.85),
}


def compute_score(answers: dict) -> int:
    """answers: {"goal": 2, "reaction_to_drawdown": 3, "concentration_preference": 3} -> סכום."""
    return sum(answers.values())


def derive_limits(score: int) -> dict:
    """ממפה ניקוד (3-9) לתקרות בפועל, באמצעות אינטרפולציה ליניארית."""
    score = max(_MIN_SCORE, min(_MAX_SCORE, score))
    fraction = (score - _MIN_SCORE) / (_MAX_SCORE - _MIN_SCORE) if _MAX_SCORE > _MIN_SCORE else 0.0

    def interpolate(low: float, high: float) -> float:
        return round(low + (high - low) * fraction, 2)

    return {
        "max_position_pct": interpolate(*_RANGES["max_position_pct"]),
        "max_sector_pct": interpolate(*_RANGES["max_sector_pct"]),
        "correlation_threshold": interpolate(*_RANGES["correlation_threshold"]),
    }


def risk_label(score: int) -> str:
    """תיאור מילולי קצר לרמת הסיכון, לתצוגה בממשק."""
    if score <= 4:
        return "שמרני"
    if score <= 7:
        return "מאוזן"
    return "אגרסיבי"


# ---------------------------------------------------------------------------
# אופק זמן - שדה נפרד לגמרי מציון הסיכון (לא משפיע על תקרות הפוזיציה/סקטור),
# אבל משנה מה נאסף ואיך מנתחים: תיק ל-20 שנה לא צריך "להתרגש" מ-RSI השבוע,
# ותיק טקטי ל-4 חודשים כן. זה קובע איזה חלון היסטוריית מחיר נמשך, ואיך המודל
# משקלל חדשות (קטליזטור קרוב מול אירוע מבני משמעותי בלבד).
# ---------------------------------------------------------------------------
TIME_HORIZON_OPTIONS = [
    {"key": "short", "label": "קצר (עד שנה, טקטי)", "price_period": "1y"},
    {"key": "medium", "label": "בינוני (1-5 שנים)", "price_period": "3y"},
    {"key": "long", "label": "ארוך (5+ שנים, חיסכון)", "price_period": "10y"},
]

_HORIZON_BY_KEY = {h["key"]: h for h in TIME_HORIZON_OPTIONS}


def horizon_price_period(time_horizon: str) -> str:
    """כמה היסטוריית מחיר למשוך, בהתאם לאופק - קצר=שנה, בינוני=3 שנים, ארוך=10 שנים."""
    return _HORIZON_BY_KEY.get(time_horizon, _HORIZON_BY_KEY["medium"])["price_period"]


def horizon_label(time_horizon: str) -> str:
    return _HORIZON_BY_KEY.get(time_horizon, _HORIZON_BY_KEY["medium"])["label"]


# ---------------------------------------------------------------------------
# אפשרות דריסה ידנית של חלון הזמן, לבדיקה ספציפית בלבד - לא משנה את ברירת המחדל
# של התיק. גם משמש כאפשרויות התצוגה של הגרף (בורר "3 חודשים / חצי שנה / שנה..." בכרטיס).
# ---------------------------------------------------------------------------
SELECTABLE_PERIODS = [
    {"key": "3mo", "label": "3 חודשים", "days": 90},
    {"key": "6mo", "label": "חצי שנה", "days": 180},
    {"key": "1y", "label": "שנה", "days": 365},
    {"key": "3y", "label": "3 שנים", "days": 365 * 3},
    {"key": "5y", "label": "5 שנים", "days": 365 * 5},
]

_PERIOD_LABELS = {p["key"]: p["label"] for p in SELECTABLE_PERIODS}
_PERIOD_DAYS = {p["key"]: p["days"] for p in SELECTABLE_PERIODS}


def period_label(period_key: str) -> str:
    return _PERIOD_LABELS.get(period_key, period_key)


def period_days(period_key: str) -> int:
    return _PERIOD_DAYS.get(period_key, 180)


def discovery_defaults(risk_score: int, time_horizon: str) -> dict:
    """
    ברירות מחדל חכמות למסך גילוי ההזדמנויות, נגזרות מהתיק הפעיל במקום קבועות:
    - תקופת המדידה נגזרת מאופק הזמן (טקטי=3 חודשים, בינוני=שנה, ארוך=שנתיים - הכי
      ארוך שהגיוני למדידת "מה חם עכשיו", גם לתיק ל-20 שנה: הניתוח המלא על המניה עצמה
      כבר ישתמש בחלון הארוך שלו בנפרד).
    - כמות הסקטורים/מניות לכל סקטור נגזרת מציון הסיכון: פרופיל שמרני/מפוזר סורק יותר
      סקטורים עם פחות מניות בכל אחד (פיזור רחב); פרופיל אגרסיבי/מרוכז סורק פחות
      סקטורים עם יותר מניות בכל אחד (ריכוז בהזדמנויות הכי חזקות).
    """
    period_by_horizon = {"short": "3mo", "medium": "1y", "long": "2y"}
    score = max(_MIN_SCORE, min(_MAX_SCORE, risk_score or 6))
    fraction = (score - _MIN_SCORE) / (_MAX_SCORE - _MIN_SCORE) if _MAX_SCORE > _MIN_SCORE else 0.5

    top_sectors = round(7 - fraction * 4)       # שמרני (fraction=0): 7 | אגרסיבי (fraction=1): 3
    stocks_per_sector = round(1 + fraction * 2)  # שמרני: 1 | אגרסיבי: 3

    return {
        "period": period_by_horizon.get(time_horizon, "1y"),
        "top_sectors": max(1, min(11, top_sectors)),
        "stocks_per_sector": max(1, min(5, stocks_per_sector)),
    }
