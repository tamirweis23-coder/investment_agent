"""
דשבורד אישי - ארכיטקטורת ריבוי תיקים. נפתח בדפדפן, כולל מהנייד באותה רשת WiFi.
הרצה: streamlit run app.py --server.address 0.0.0.0
"""

import streamlit as st
import altair as alt
import pandas as pd
import numpy as np
import sys, os
sys.path.append(os.path.dirname(__file__))

import config
from db import database
from data_sources import yahoo
from calc import performance as performance_calc, risk_profile, portfolio as portfolio_calc
from agents.orchestrator import run_full_analysis, discover_opportunities

st.set_page_config(page_title="סוכן ההשקעות שלי", page_icon="📊", layout="wide")
database.init_db()

DEMO_MODE = not bool(config.ANTHROPIC_API_KEY)

# ---------------------------------------------------------------------------
# מצב דמו - נתונים קבועים לתצוגה כשאין מפתח API אמיתי
# ---------------------------------------------------------------------------
_DEMO_RECOMMENDATIONS = ["Strong_Buy", "Tactical_Buy", "Hold", "Avoid"]
_DEMO_EXPLANATIONS = {
    "Strong_Buy": ("הצמיחה בהכנסות מתמשכת ברבעונים האחרונים, והמניה נסחרת מעל הממוצע הנע ל-50 יום "
                   "במגמת עלייה ברורה. המכפיל עדיין סביר ביחס לענף."),
    "Tactical_Buy": ("הנתונים הטכניים תומכים בכניסה לטווח קצר, אך המכפיל הנוכחי גבוה מהממוצע ההיסטורי "
                      "של החברה - כדאי להיזהר מהחזקה ארוכת טווח."),
    "Hold": "אין כרגע קטליזטור ברור לשינוי מגמה - המניה נסחרת בטווח יציב ללא איתות חד-משמעי.",
    "Avoid": "יחס החוב ל-EBITDA עלה משמעותית ברבעון האחרון, והמניה נסחרת מתחת לממוצע הנע ל-200 יום.",
}
_DEMO_SIMPLE = {
    "Strong_Buy": "לפי מה שבדקנו, זה נראה כרגע כמו הזדמנות טובה יחסית.",
    "Tactical_Buy": "המצב נראה טוב לטווח קצר, אבל לא בטוח שכדאי להישאר בפנים לאורך זמן.",
    "Hold": "אין כרגע סיבה טובה לזוז - לא לקנות יותר, אבל גם לא למכור.",
    "Avoid": "יש יותר מדי סימני אזהרה כרגע - עדיף לחכות בצד.",
}


def _demo_seed(ticker: str) -> int:
    """seed דטרמיניסטי מהטיקר - לוקח בחשבון גם את המיקום של כל תו, לא רק את הסכום,
    כדי לצמצם התנגשויות בין טיקרים שונים עם אותם תווים (למשל CVX ו-LLY התנגשו בעבר)."""
    return sum(ord(c) * (i + 1) for i, c in enumerate(ticker))


def _demo_sector_for_ticker(ticker: str) -> str:
    """מחפש את הסקטור האמיתי של הטיקר מתוך יקום הסקטורים המוגדר (config.SECTOR_UNIVERSE_US/TA),
    כדי שנתוני הדמו יהיו נכונים (לא "Technology" קבוע לכולם, כמו שהיה בעבר)."""
    for etf, universe in config.SECTOR_UNIVERSE_US.items():
        if ticker in universe:
            return config.SECTOR_ETFS_US[etf]
    for sector_name, universe in config.SECTOR_UNIVERSE_TA.items():
        if ticker in universe:
            return sector_name
    return "לא ידוע"


def _demo_price_history(ticker: str, n_days: int = 365 * 5) -> list[dict]:
    seed = _demo_seed(ticker)
    rng = np.random.default_rng(seed)
    start_price = 100 + (seed % 300)
    daily_returns = rng.normal(loc=0.0007, scale=0.016, size=n_days)
    prices = start_price * np.cumprod(1 + daily_returns)
    dates = pd.bdate_range(end=pd.Timestamp.today(), periods=n_days)
    return [{"date": str(d.date()), "close": round(float(p), 2)} for d, p in zip(dates, prices)]


def generate_demo_report(ticker: str) -> dict:
    ticker = ticker.upper()
    seed = _demo_seed(ticker)
    idx = seed % len(_DEMO_RECOMMENDATIONS)
    rec = _DEMO_RECOMMENDATIONS[idx]
    confidence = 55 + (seed % 35)
    price_history = _demo_price_history(ticker)
    price = price_history[-1]["close"]

    return {
        "ticker": ticker,
        "raw_data": {"letf_info": None, "technical_snapshot": {"current_price": price},
                     "price_history": price_history, "sector": _demo_sector_for_ticker(ticker)},
        "final": {
            "final_recommendation": rec,
            "overall_confidence_score": confidence,
            "explanation": _DEMO_EXPLANATIONS[rec],
            "key_risk": "תנודתיות שוק כללית עלולה להשפיע על התזמון, ללא קשר לנתונים הספציפיים של החברה.",
            "simple_explanation": _DEMO_SIMPLE[rec],
        },
        "portfolio_risk": {"has_active_portfolio": False},
    }


def generate_demo_discovery(market: str, portfolio_id: int | None) -> dict:
    demo_sectors_us = [
        {"sector_hebrew": "טכנולוגיה", "return_pct": 28.4}, {"sector_hebrew": "אנרגיה", "return_pct": 19.1},
        {"sector_hebrew": "בריאות", "return_pct": 14.2}, {"sector_hebrew": "פיננסים", "return_pct": 11.8},
        {"sector_hebrew": "תקשורת", "return_pct": 9.3},
    ]
    demo_sectors_ta = [
        {"sector_hebrew": "בנקים", "return_pct": 22.5}, {"sector_hebrew": "ביטוח ופיננסים", "return_pct": 17.9},
        {"sector_hebrew": "נדל\"ן", "return_pct": 13.4}, {"sector_hebrew": "כימיה ותעשייה", "return_pct": 10.1},
        {"sector_hebrew": "תקשורת", "return_pct": 8.7},
    ]
    demo_sectors = demo_sectors_us if market == "US" else demo_sectors_ta
    demo_tickers_us = ["NVDA", "AAPL", "XOM", "UNH", "JPM", "META", "MSFT", "CVX", "LLY", "GOOGL"]
    demo_tickers_ta = ["LUMI.TA", "POLI.TA", "HARL.TA", "MGDL.TA", "AZRG.TA", "ICL.TA", "BEZQ.TA", "PTNR.TA", "DSCT.TA", "MLSR.TA"]
    demo_tickers = demo_tickers_us if market == "US" else demo_tickers_ta

    analyzed = []
    for i, sector in enumerate(demo_sectors):
        for j in range(2):
            ticker = demo_tickers[(i * 2 + j) % len(demo_tickers)]
            report = generate_demo_report(ticker)
            report["discovery_context"] = {
                "sector_hebrew": sector["sector_hebrew"], "sector_return_pct": sector["return_pct"],
                "stock_return_pct": round(sector["return_pct"] + (j * 2.5), 1),
            }
            analyzed.append(report)

    basket = None
    if portfolio_id is not None:
        picks = [a["ticker"] for a in analyzed if a["final"]["final_recommendation"] in ("Strong_Buy", "Tactical_Buy")][:4]
        if not picks:
            picks = [a["ticker"] for a in analyzed[:3]]
        basket = {
            "selected_tickers": picks,
            "rationale": ("בהתבסס על פרופיל הסיכון של התיק, השילוב הזה מאזן בין מניות עם מומנטום חזק "
                          "בסקטורים המובילים לבין רמת ביטחון גבוהה יחסית בניתוח. זו דוגמת דמו בלבד."),
            "simple_explanation": "אלה כמה מניות שנראות מבטיחות יחד, לפי הבדיקה - בדמו בלבד, לא המלצה אמיתית.",
        }

    return {"market": market, "sector_ranking": demo_sectors, "period": "1y",
            "analyzed_candidates": analyzed, "basket_recommendation": basket}


# ---------------------------------------------------------------------------
# עיצוב: בהשראת Apple Stocks
# ---------------------------------------------------------------------------
_PALETTE = {
    "bg": "#FFFFFF", "surface": "#F7F7F6", "surface_2": "#ECECEA", "text": "#1C1C1C",
    "muted": "#6B6B68", "border": "rgba(0,0,0,0.12)",
    "buy": "#1F9254", "risk": "#D92D20", "hold": "#B25E09", "tactical": "#2563EB",
}
_REC_COLOR = {"Strong_Buy": _PALETTE["buy"], "Tactical_Buy": _PALETTE["tactical"],
              "Hold": _PALETTE["hold"], "Avoid": _PALETTE["risk"], "Short": _PALETTE["risk"]}
_REC_HEBREW = {"Strong_Buy": "קנייה חזקה", "Tactical_Buy": "קנייה טקטית", "Hold": "החזקה",
               "Avoid": "הימנעות", "Short": "שורט"}

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Rubik:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;600&display=swap');
html, body {{ font-family: -apple-system, BlinkMacSystemFont, 'Rubik', 'Segoe UI', sans-serif;
    background-color: {_PALETTE["bg"]} !important; }}
.stApp {{ direction: rtl; background-color: {_PALETTE["bg"]}; }}
.block-container {{ direction: rtl; text-align: right; padding-top: 1.5rem; max-width: 950px; }}
body, .stApp, .stMarkdown, .stMarkdown p, .stMarkdown li, .stMarkdown span,
[data-testid="stMarkdownContainer"], [data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li, [data-testid="stMarkdownContainer"] span,
label, .stCaptionContainer, h1, h2, h3, h4 {{ color: {_PALETTE["text"]} !important; }}
h1, h2, h3, p, li, label {{ text-align: right; }}
.stTabs [data-baseweb="tab-list"] {{ direction: rtl; gap: 4px; }}
.stTabs [data-baseweb="tab"] {{ font-weight: 600; }}
.stTextInput input, .stNumberInput input, .stSelectbox div[data-baseweb="select"] {{
    text-align: right; direction: rtl; }}
.stChatMessage {{ direction: rtl; text-align: right; }}
.stButton button {{ border-radius: 10px !important; font-weight: 600 !important; }}
/* גרפי Vega-Lite (Altair) בנויים מטבעם ל-LTR - הכלה שלהם בתוך עמוד RTL גורמת לפעמים
   לחיתוך/חפיפה של תוויות (במיוחד תוויות עבריות ארוכות בציר Y). כופים LTR רק על הגרף עצמו. */
[data-testid="stVegaLiteChart"], [data-testid="stArrowVegaLiteChart"], .vega-embed {{ direction: ltr; }}
.app-title {{ font-size: 2em; font-weight: 800; text-align: right; margin-bottom: 2px;
    color: {_PALETTE["text"]}; letter-spacing: -0.02em; }}
.app-subtitle {{ text-align: right; color: {_PALETTE["muted"]}; margin-bottom: 18px;
    font-size: 0.98em; line-height: 1.5; }}
.rec-header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 2px; }}
.rec-ticker {{ font-family: 'JetBrains Mono', monospace; font-size: 1.35em; font-weight: 700;
    color: {_PALETTE["text"]}; }}
.rec-badge {{ display: inline-block; padding: 6px 14px; border-radius: 100px; font-weight: 700;
    font-size: 0.85em; color: #000; }}
.conf-row {{ display: flex; align-items: center; gap: 10px; margin: 10px 0 16px 0; }}
.conf-bar-track {{ background-color: {_PALETTE["surface_2"]}; border-radius: 6px; height: 6px;
    flex: 1; overflow: hidden; }}
.conf-bar-fill {{ height: 100%; border-radius: 6px; }}
.conf-label {{ font-family: 'JetBrains Mono', monospace; font-size: 0.85em; color: {_PALETTE["muted"]};
    white-space: nowrap; }}
.explanation {{ font-size: 1.05em; line-height: 1.7; margin-bottom: 12px; color: {_PALETTE["text"]}; }}
.key-risk {{ color: {_PALETTE["risk"]}; font-size: 0.92em; line-height: 1.6; margin-bottom: 8px;
    padding-right: 14px; border-right: 2px solid {_PALETTE["risk"]}; }}
.simple-box {{ background-color: {_PALETTE["surface_2"]}; border-radius: 12px; padding: 14px 18px;
    margin-top: 12px; font-size: 1em; line-height: 1.65; color: {_PALETTE["text"]}; }}
.basket-box {{ background-color: {_PALETTE["surface"]}; border: 1.5px solid {_PALETTE["tactical"]};
    border-radius: 16px; padding: 22px 26px; margin: 16px 0; }}
.muted {{ color: {_PALETTE["muted"]}; font-size: 0.92em; }}
.metric-num {{ font-family: 'JetBrains Mono', monospace; font-weight: 700; font-size: 1.6em;
    color: {_PALETTE["text"]}; letter-spacing: -0.02em; }}
.disclaimer {{ color: {_PALETTE["muted"]}; font-size: 0.82em; line-height: 1.5; margin-top: 8px; }}
.basket-pick-badge {{ display: inline-block; background-color: {_PALETTE["buy"]}; color: #fff;
    font-size: 0.78em; font-weight: 700; padding: 3px 10px; border-radius: 20px; margin-bottom: 8px; }}
.field-error {{ border: 1px solid {_PALETTE["risk"]}; background-color: rgba(217,45,32,0.08);
    color: {_PALETTE["risk"]}; padding: 4px 10px; border-radius: 6px; font-size: 0.85em; margin-top: 4px; }}
</style>
""", unsafe_allow_html=True)


def build_price_chart(price_history: list[dict], height: int = 130):
    df = pd.DataFrame(price_history)
    df["date"] = pd.to_datetime(df["date"])
    trend_color = _PALETTE["buy"] if df["close"].iloc[-1] >= df["close"].iloc[0] else _PALETTE["risk"]
    base = alt.Chart(df).encode(
        x=alt.X("date:T", axis=None),
        y=alt.Y("close:Q", axis=alt.Axis(title=None, tickCount=3, labelColor=_PALETTE["muted"],
                                          labelFontSize=10, gridColor="rgba(0,0,0,0.08)"),
                scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("date:T", title="תאריך"), alt.Tooltip("close:Q", title="מחיר", format=".2f")],
    )
    area = base.mark_area(opacity=0.15, color=trend_color)
    line = base.mark_line(color=trend_color, strokeWidth=2.2)
    return (area + line).properties(height=height).configure_view(strokeWidth=0).configure(background="transparent")


import itertools
_card_counter = itertools.count()


def render_recommendation_card(report: dict, portfolio_id: int | None = None, currency: str = "",
                                 highlighted: bool = False):
    final = report["final"]
    ticker = report["ticker"]
    rec_key = final.get("final_recommendation", "")
    rec_color = _REC_COLOR.get(rec_key, _PALETTE["muted"])
    rec_hebrew = _REC_HEBREW.get(rec_key, rec_key)
    confidence = final.get("overall_confidence_score", 0)
    card_id = next(_card_counter)  # מפתח ייחודי לכרטיס, גם אם אותו טיקר מופיע כמה פעמים באותו רינדור
    current_price = report["raw_data"].get("technical_snapshot", {}).get("current_price")
    card_key = f"card_{ticker}_{card_id}"

    if highlighted:
        # מסגרת ירוקה למניה שנכללת בהצעת התיק - ממוקד לפי st-key-* שסטרימליט מוסיף
        # אוטומטית כשנותנים key לקונטיינר. best-effort: תלוי בגרסת Streamlit, לא
        # מובטח לתמיד להיראות זהה - הבדג' הטקסטואלי למטה הוא הגיבוי המובטח.
        st.markdown(f"""<style>
        .st-key-{card_key} {{ border: 2px solid {_PALETTE["buy"]} !important;
            background-color: rgba(31,146,84,0.06) !important; }}
        </style>""", unsafe_allow_html=True)

    with st.container(border=True, key=card_key):
        price_html = f'<span class="muted" style="font-family:\'JetBrains Mono\',monospace;">{current_price:,.2f}{currency}</span>' if current_price else ""
        badge_html = '<div class="basket-pick-badge">🎯 מומלצת בהצעת התיק</div>' if highlighted else ""
        st.markdown(f"""
        {badge_html}
        <div class="rec-header">
            <span class="rec-ticker">{ticker}</span>
            {price_html}
            <span class="rec-badge" style="background-color:{rec_color};">{rec_hebrew}</span>
        </div>
        <div class="conf-row">
            <span class="conf-label">{confidence}% ביטחון</span>
            <div class="conf-bar-track"><div class="conf-bar-fill" style="width:{confidence}%; background-color:{rec_color};"></div></div>
        </div>
        """, unsafe_allow_html=True)

        if portfolio_id is not None:
            add_col1, add_col2, add_col3 = st.columns([1.1, 1.3, 1.6])
            add_mode = add_col1.radio(
                "מצב הוספה", ["יח'", currency or "$"], key=f"add_mode_{ticker}_{card_id}",
                label_visibility="collapsed", horizontal=True,
            )
            add_value = add_col2.number_input(
                "ערך", min_value=0.01, value=1.0, step=1.0,
                key=f"add_value_{ticker}_{card_id}", label_visibility="collapsed",
            )
            if add_col3.button("➕ הוסף לתיק", key=f"add_to_portfolio_{ticker}_{card_id}",
                                use_container_width=True):
                try:
                    sector = report["raw_data"].get("sector")
                    avg_cost = current_price or 0.0
                    if add_mode == "יח'":
                        final_qty = add_value
                    else:
                        final_qty = round(add_value / avg_cost, 4) if avg_cost else 0.0
                    database.upsert_holding(portfolio_id, ticker, final_qty, avg_cost, sector)
                    st.success(f"{ticker} נוסף לתיק ({final_qty:g} יחידות, במחיר {avg_cost:,.2f}{currency} - "
                               f"ניתן לערוך כמות ומחיר בטאב 'אחזקות ופרופיל'). זו הוספה למעקב בכלי בלבד, "
                               f"לא רכישה אמיתית.")
                except Exception as e:
                    st.error(f"שגיאה בהוספה לתיק: {e}")

        price_history = report["raw_data"].get("price_history")
        if price_history:
            period_labels = [p["label"] for p in risk_profile.SELECTABLE_PERIODS]
            default_idx = 1  # חצי שנה כברירת מחדל - נקודת איזון סבירה
            chosen_label = st.radio("טווח תצוגה", period_labels, index=default_idx, horizontal=True,
                                     key=f"chart_period_{ticker}_{card_id}", label_visibility="collapsed")
            chosen_key = next(p["key"] for p in risk_profile.SELECTABLE_PERIODS if p["label"] == chosen_label)
            n_days = risk_profile.period_days(chosen_key)
            filtered_history = price_history[-n_days:] if len(price_history) > n_days else price_history
            if len(filtered_history) >= 2:
                st.altair_chart(build_price_chart(filtered_history), use_container_width=True)

        html = f'<div class="explanation">{final.get("explanation", "")}</div>'
        key_risk = final.get("key_risk")
        if key_risk:
            html += f'<div class="key-risk">⚠ סיכון מרכזי: {key_risk}</div>'

        if final.get("grounding_warning"):
            html += f'<div class="key-risk">🔍 {final["grounding_warning"]}</div>'

        letf_info = report["raw_data"].get("letf_info")
        if letf_info:
            html += (f'<div class="key-risk">⚠ מכשיר ממונף (x{letf_info["leverage_factor"]}) - שחיקה משוערת: '
                      f'{letf_info["adjusted_estimated_decay_pct"]}%</div>')

        portfolio_risk = report.get("portfolio_risk", {})
        if portfolio_risk.get("has_active_portfolio"):
            sizing = portfolio_risk.get("position_sizing_recommendation", {})
            html += (f'<div class="muted">💰 גודל פוזיציה מומלץ: {sizing.get("recommended_position_pct", 0)}% '
                      f'(כ-{sizing.get("recommended_position_amount", 0):,.0f})</div>')
            if sizing.get("sector_concentration_warning"):
                html += f'<div class="key-risk">⚠ {sizing["sector_concentration_warning"]}</div>'
            warnings = portfolio_risk.get("high_correlation_warnings", [])
            if warnings:
                corr_str = ", ".join(f'{w["ticker"]} ({w["correlation"]})' for w in warnings)
                html += f'<div class="key-risk">⚠ קורלציה גבוהה עם: {corr_str}</div>'

        simple = final.get("simple_explanation", "")
        if simple:
            html += f'<div class="simple-box">💬 בשפה פשוטה: {simple}</div>'

        st.markdown(html, unsafe_allow_html=True)


def html(content: str):
    """
    עטיפה ל-st.markdown שתמיד מפעילה unsafe_allow_html=True - קיימת בכוונה כדי למנוע
    בדיוק את סוג הבאג שתפסנו (HTML גולמי שמוצג כטקסט כי שכחנו את הדגל בקריאה ישירה
    ל-st.markdown). לכל HTML חדש שנכתוב, עדיף לעבור דרך הפונקציה הזו.
    """
    st.markdown(content, unsafe_allow_html=True)


def fmt_money(value: float, currency: str, color: str = None) -> str:
    """
    מעצב סכום כסף בצורה בטוחה ל-RTL - עוטף ב-<span dir="ltr"> כדי שסימן המינוס יופיע
    תמיד בצד הנכון (שמאל למספר). לא כופה סימן + על ערכים חיוביים - רק הצבע (ירוק/אדום)
    מסמן את הכיוון; מינוס עדיין מופיע כרגיל על ערכים שליליים (זה חלק מהמספר עצמו).
    """
    text = f"{value:,.0f}{currency}"
    style = f"color:{color};" if color else ""
    return f'<span dir="ltr" style="{style}">{text}</span>'


def get_usd_ils_rate() -> float:
    """שער דולר-שקל חי, לתצוגה בלבד במסך המסכם - לא משפיע על שום חישוב פנימי בתיקים."""
    try:
        hist = yahoo.get_price_history("ILS=X", period="5d")
        return float(hist["Close"].iloc[-1])
    except Exception:
        return 3.7  # נפילה חזרה לערך משוער אם אין גישה - רק לתצוגה


# ---------------------------------------------------------------------------
# כותרת
# ---------------------------------------------------------------------------
st.markdown('<div class="app-title">📊 סוכן ההשקעות שלי</div>', unsafe_allow_html=True)
if DEMO_MODE:
    st.markdown(
        '<div class="app-subtitle">🎬 <b>מצב דמו</b> - לא הוגדר מפתח API אמיתי, מוצגים נתוני דוגמה '
        'קבועים ולא ניתוח אמיתי. להרצה עם ניתוח אמיתי, הגדר ANTHROPIC_API_KEY (ראה README).</div>',
        unsafe_allow_html=True,
    )

# ---------------------------------------------------------------------------
# ניהול תיקים - בורר תיק פעיל + יצירת תיק חדש, מחוץ לטאבים כי זה קונטקסט גלובלי
# ---------------------------------------------------------------------------
portfolios = database.get_all_portfolios()

with st.expander("⚙️ ניהול תיקים", expanded=(len(portfolios) == 0)):
    if not portfolios:
        st.markdown("**אין לך תיקים עדיין - צור את הראשון כדי להתחיל.**")
    else:
        st.markdown("**התיקים שלך:**")
        for p in portfolios:
            label = risk_profile.risk_label(p["risk_score"] or 6)
            st.markdown(f"- **{p['name']}** | שוק: {p['market']} | הון: {p['total_capital']:,.0f}{p['currency']} | "
                        f"סיכון: {label} | אופק: {risk_profile.horizon_label(p.get('time_horizon', 'medium'))}")

    st.markdown("---")
    st.markdown("**צור תיק חדש**")
    with st.form("create_portfolio_form"):
        c1, c2, c3 = st.columns(3)
        new_name = c1.text_input("שם התיק")
        name_error_slot = c1.empty()
        new_market = c2.selectbox("שוק", ["US", "TA"], format_func=lambda m: "ארה\"ב" if m == "US" else "ת\"א")
        new_capital = c3.number_input("הון כולל", min_value=0.0, step=1000.0)
        capital_error_slot = c3.empty()

        st.markdown("**פרופיל סיכון:**")
        risk_answers = {}
        for q in risk_profile.RISK_QUESTIONS:
            choice = st.selectbox(q["question"], [o["label"] for o in q["options"]], key=f"new_{q['key']}")
            risk_answers[q["key"]] = next(o["score"] for o in q["options"] if o["label"] == choice)

        horizon_choice = st.selectbox(
            "אופק ההשקעה (משנה איך המערכת מנתחת - לא רק כמה מסוכן להיות)",
            [h["label"] for h in risk_profile.TIME_HORIZON_OPTIONS], index=1, key="new_horizon",
        )
        new_horizon = next(h["key"] for h in risk_profile.TIME_HORIZON_OPTIONS if h["label"] == horizon_choice)

        if st.form_submit_button("צור תיק ➕", use_container_width=True):
            name_valid = bool(new_name.strip())
            capital_valid = new_capital > 0
            if not name_valid:
                name_error_slot.markdown('<div class="field-error">נא למלא שם תיק</div>', unsafe_allow_html=True)
            if not capital_valid:
                capital_error_slot.markdown('<div class="field-error">נא למלא הון כולל תקין (גדול מ-0)</div>',
                                             unsafe_allow_html=True)
            if name_valid and capital_valid:
                currency = "$" if new_market == "US" else "₪"
                score = risk_profile.compute_score(risk_answers)
                database.create_portfolio(new_name.strip(), new_market, currency, new_capital, score,
                                           risk_answers, new_horizon)
                st.success(f"תיק '{new_name}' נוצר!")
                st.rerun()

    if portfolios:
        st.markdown("---")
        st.markdown("**מחיקת תיק**")
        del_options = {f"{p['name']} (#{p['id']})": p["id"] for p in portfolios}
        del_choice = st.selectbox("בחר תיק למחיקה", list(del_options.keys()), key="del_portfolio_select")
        if st.button("🗑 מחק תיק שנבחר", key="delete_portfolio_btn"):
            database.delete_portfolio(del_options[del_choice])
            st.success("התיק נמחק.")
            st.rerun()

portfolios = database.get_all_portfolios()  # רענון אחרי יצירה/מחיקה אפשרית

if not portfolios:
    st.info("👆 צור תיק ראשון בפינת 'ניהול תיקים' למעלה כדי להתחיל להשתמש בכלי.")
    st.stop()

portfolio_options = {f"{p['name']} ({'ארה\"ב' if p['market']=='US' else 'ת\"א'})": p["id"] for p in portfolios}
active_label = st.selectbox("📁 תיק פעיל", list(portfolio_options.keys()))
active_portfolio_id = portfolio_options[active_label]
active_portfolio = database.get_portfolio(active_portfolio_id)

if not DEMO_MODE and not config.ANTHROPIC_API_KEY:
    st.stop()

# ---------------------------------------------------------------------------
# טאבים ראשיים
# ---------------------------------------------------------------------------
tab_holdings, tab_discover, tab_quick, tab_perf, tab_chat = st.tabs(
    ["💼 פרופיל אחזקות", "🧭 גילוי הזדמנויות", "🔍 בדיקת מניה בודדת", "📈 ביצועים", "💬 שיחה"]
)

# --- טאב: גילוי הזדמנויות - הכלי המרכזי ---
with tab_discover:
    st.markdown(
        f"**זה הכלי המרכזי כאן** - סריקה בשוק {'ארה\"ב' if active_portfolio['market']=='US' else 'ת\"א'} "
        f"(לפי התיק הפעיל: {active_portfolio['name']}). לא צריך לדעת מראש איזו מניה לבדוק."
    )
    disc_defaults = risk_profile.discovery_defaults(active_portfolio.get("risk_score"),
                                                      active_portfolio.get("time_horizon", "medium"))
    period_options = ["1mo", "3mo", "6mo", "1y", "2y"]
    default_period_idx = period_options.index(disc_defaults["period"]) if disc_defaults["period"] in period_options else 3

    col1, col2, col3 = st.columns(3)
    period = col1.selectbox(
        "תקופת מדידה", period_options, index=default_period_idx,
        help="כמה זמן אחורה בודקים את תשואת המחיר, כדי לדרג את הסקטורים והמניות לפי מומנטום. "
             "ברירת המחדל נגזרת מאופק הזמן של התיק הפעיל - תיק טקטי מתחיל מ-3 חודשים, תיק "
             "ארוך טווח מ-שנתיים. תקופה ארוכה יותר משקפת מגמה מבנית ויציבה יותר; קצרה יותר "
             "רגישה לתנועות אחרונות. אפשר לשנות בכל רגע.",
    )
    n_sectors = col2.number_input(
        "כמה סקטורים מובילים", min_value=1, max_value=11, value=disc_defaults["top_sectors"],
        help="ברירת המחדל נגזרת מפרופיל הסיכון של התיק: פרופיל שמרני/מפוזר סורק יותר סקטורים "
             "(פיזור רחב), פרופיל אגרסיבי/מרוכז סורק פחות (התמקדות בהזדמנויות הכי חזקות).",
    )
    n_per_sector = col3.number_input(
        "כמה מניות לכל סקטור", min_value=1, max_value=5, value=disc_defaults["stocks_per_sector"],
    )

    st.caption(f"⚠ הרצה זו מריצה ניתוח LLM מלא על עד {int(n_sectors) * int(n_per_sector)} מניות - "
               f"יקרה ואיטית יותר מבדיקת מניה בודדת.")

    if "discovery_result" not in st.session_state:
        st.session_state.discovery_result = None

    if st.button("🧭 סרוק סקטורים וגלה הזדמנויות", use_container_width=True, type="primary"):
        with st.spinner("סורק סקטורים ומריץ ניתוח על המועמדות המובילות... זה יכול לקחת דקה-שתיים"):
            try:
                if DEMO_MODE:
                    st.session_state.discovery_result = generate_demo_discovery(active_portfolio["market"], active_portfolio_id)
                else:
                    st.session_state.discovery_result = discover_opportunities(
                        market=active_portfolio["market"], period=period, top_sectors=int(n_sectors),
                        stocks_per_sector=int(n_per_sector), portfolio_id=active_portfolio_id,
                    )
            except Exception as e:
                st.error(f"שגיאה בסריקה: {e}")

    # התוצאה מוצגת תמיד מתוך session_state, לא רק מיד אחרי לחיצת הכפתור - כך שינוי בורר
    # התצוגה בגרף (או כל אינטראקציה אחרת) לא "מוחק" את התוצאות עם ה-rerun הבא של סטרימליט.
    result = st.session_state.discovery_result
    if result:
        st.markdown(f"#### הסקטורים המובילים ({result['period']})")
        sector_df = pd.DataFrame(result["sector_ranking"])
        if not sector_df.empty:
            chart = alt.Chart(sector_df).mark_bar(color=_PALETTE["tactical"], cornerRadiusEnd=6).encode(
                x=alt.X("return_pct:Q", title="תשואה בתקופה (%)", axis=alt.Axis(labelColor=_PALETTE["muted"], titleColor=_PALETTE["muted"])),
                y=alt.Y("sector_hebrew:N", sort="-x", title=None,
                        axis=alt.Axis(labelColor=_PALETTE["text"], labelLimit=200, labelFontSize=13,
                                      labelPadding=6, ticks=False, domain=False)),
                tooltip=[alt.Tooltip("sector_hebrew:N", title="סקטור"),
                         alt.Tooltip("return_pct:Q", title="תשואה %", format=".1f")],
            ).properties(height=42 * len(sector_df)).configure_view(strokeWidth=0).configure(background="transparent")
            st.altair_chart(chart, use_container_width=True)

        basket_tickers = set()
        if result.get("basket_recommendation"):
            basket = result["basket_recommendation"]
            basket_tickers = set(basket.get("selected_tickers", []))
            tickers_str = " · ".join(basket.get("selected_tickers", []))
            st.markdown(f"""
            <div class="basket-box">
                <div style="font-size:1.2em; font-weight:800; margin-bottom:10px;">🎯 הצעת תיק: {tickers_str}</div>
                <div class="explanation">{basket.get("rationale", "")}</div>
                <div class="simple-box">💬 בשפה פשוטה: {basket.get("simple_explanation", "")}</div>
            </div>
            """, unsafe_allow_html=True)

        st.markdown("#### כל המניות שנבדקו בסקטורים המובילים")
        st.caption("🟢 מסגרת ירוקה = המניה נכללת בהצעת התיק למעלה.")
        for candidate_report in result["analyzed_candidates"]:
            ctx = candidate_report.get("discovery_context", {})
            pct = ctx.get("stock_return_pct", 0)
            pct_color = _PALETTE["buy"] if pct >= 0 else _PALETTE["risk"]
            st.markdown(f'<div class="muted">📂 {ctx.get("sector_hebrew")} '
                         f'(תשואת מניה בתקופה: <span dir="ltr" style="color:{pct_color};">{pct:.1f}%</span>)</div>',
                         unsafe_allow_html=True)
            render_recommendation_card(candidate_report, portfolio_id=active_portfolio_id,
                                        currency=active_portfolio["currency"],
                                        highlighted=(candidate_report["ticker"] in basket_tickers))

# --- טאב: בדיקת מניה בודדת ---
with tab_quick:
    st.markdown("בדוק מניה ספציפית שאתה כבר שוקל, בהקשר של התיק הפעיל.")

    _known_tickers = sorted(
        {t for lst in config.SECTOR_UNIVERSE_US.values() for t in lst}
        | {t for lst in config.SECTOR_UNIVERSE_TA.values() for t in lst}
    )
    _other_option = "אחר (הקלד ידנית)"
    col1, col2 = st.columns([3, 1])
    ticker_choice = col1.selectbox(
        "בחר טיקר", ["— בחר —"] + _known_tickers + [_other_option], label_visibility="collapsed",
    )
    if ticker_choice == _other_option:
        ticker_input = col1.text_input("הקלד טיקר ידנית", placeholder="לדוגמה: NVDA")
    elif ticker_choice == "— בחר —":
        ticker_input = ""
    else:
        ticker_input = ticker_choice
    run_clicked = col2.button("נתח 🔍", use_container_width=True)

    default_period = risk_profile.horizon_price_period(active_portfolio.get("time_horizon", "medium"))
    period_keys_extended = ["3mo", "6mo", "1y", "3y", "5y", "10y"]
    period_display = {"3mo": "3 חודשים", "6mo": "חצי שנה", "1y": "שנה", "3y": "3 שנים",
                       "5y": "5 שנים", "10y": "10 שנים"}
    default_idx = period_keys_extended.index(default_period) if default_period in period_keys_extended else 2
    override_choice = st.selectbox(
        "טווח הניתוח לבדיקה הזו (ברירת מחדל לפי אופק התיק, אפשר לשנות)",
        [period_display[k] for k in period_keys_extended], index=default_idx,
    )
    override_period = next(k for k, v in period_display.items() if v == override_choice)

    if "quick_analysis_result" not in st.session_state:
        st.session_state.quick_analysis_result = None

    if run_clicked and ticker_input.strip():
        with st.spinner(f"מנתח את {ticker_input.upper()}..."):
            try:
                if DEMO_MODE:
                    st.session_state.quick_analysis_result = generate_demo_report(ticker_input.strip())
                else:
                    st.session_state.quick_analysis_result = run_full_analysis(
                        ticker_input.strip(), portfolio_id=active_portfolio_id,
                        source="manual", price_period_override=override_period)
            except Exception as e:
                st.error(f"שגיאה בניתוח: {e}")

    # מוצג תמיד מתוך session_state - כך שינוי טווח התצוגה בגרף לא מוחק את התוצאה
    if st.session_state.quick_analysis_result:
        render_recommendation_card(st.session_state.quick_analysis_result, portfolio_id=active_portfolio_id,
                                    currency=active_portfolio["currency"])

# --- טאב: אחזקות ופרופיל סיכון (משולב, של התיק הפעיל) ---
with tab_holdings:
    # ============ חלק א׳: סקירה מצטברת של כל התיקים (לשעבר טאב נפרד) ============
    usd_ils = get_usd_ils_rate()
    total_capital_ils = 0.0
    total_current_value_ils = 0.0
    portfolio_cards = []
    value_over_time_series = []

    for p_overview in portfolios:
        p_holdings = database.get_holdings(p_overview["id"])
        p_prices = {}
        for h in p_holdings:
            try:
                hist = yahoo.get_price_history(h["ticker"], period="5d")
                p_prices[h["ticker"]] = float(hist["Close"].iloc[-1])
            except Exception:
                continue
        current_value = portfolio_calc.current_portfolio_value(p_holdings, p_prices)
        total_gain = current_value - sum(h["shares"] * h["avg_cost"] for h in p_holdings)
        sectors = portfolio_calc.sector_exposure(p_holdings, p_prices, p_overview["total_capital"])

        fx = usd_ils if p_overview["currency"] == "$" else 1.0
        total_capital_ils += p_overview["total_capital"] * fx
        total_current_value_ils += current_value * fx

        portfolio_cards.append({"portfolio": p_overview, "holdings": p_holdings, "current_value": current_value,
                                 "total_gain": total_gain, "sectors": sectors})

        value_series = portfolio_calc.portfolio_value_over_time(p_holdings, period="5y")
        if not value_series.empty:
            value_over_time_series.append(value_series * fx)

    total_gain_ils = sum(
        card["total_gain"] * (usd_ils if card["portfolio"]["currency"] == "$" else 1.0)
        for card in portfolio_cards
    )

    st.markdown("#### סיכום מצטבר (כל התיקים, מומר ל-₪)")
    c1, c2 = st.columns(2)
    c1.markdown(f'<div class="metric-num">{fmt_money(total_capital_ils, "₪")}</div>'
                 f'<div class="muted">הון כולל מוגדר</div>', unsafe_allow_html=True)
    overview_gain_color = _PALETTE["buy"] if total_gain_ils >= 0 else _PALETTE["risk"]
    c2.markdown(f'<div class="metric-num">{fmt_money(total_gain_ils, "₪", color=overview_gain_color)}</div>'
                 f'<div class="muted">רווח/הפסד מצטבר</div>', unsafe_allow_html=True)
    html(f'<div class="disclaimer">שער דולר-שקל בשימוש: {usd_ils:.3f} (מוחל על כל הטווח ההיסטורי '
         'להלן, לתצוגה בלבד).</div>')

    if value_over_time_series:
        st.markdown("#### מגמת שווי מצטבר - כל התיקים יחד")
        combined_df = pd.concat(value_over_time_series, axis=1).sort_index().ffill().bfill()
        total_over_time = combined_df.sum(axis=1)
        trend_df = pd.DataFrame({"תאריך": total_over_time.index, "שווי": total_over_time.values})
        trend_chart = alt.Chart(trend_df).mark_line(color=_PALETTE["tactical"], strokeWidth=2.2).encode(
            x=alt.X("תאריך:T", title=None, axis=alt.Axis(labelColor=_PALETTE["muted"])),
            y=alt.Y("שווי:Q", title=None, scale=alt.Scale(zero=False), axis=alt.Axis(labelColor=_PALETTE["muted"])),
            tooltip=[alt.Tooltip("תאריך:T", title="תאריך"), alt.Tooltip("שווי:Q", title="שווי (₪)", format=",.0f")],
        ).properties(height=220).configure_view(strokeWidth=0).configure(background="transparent")
        st.altair_chart(trend_chart, use_container_width=True)
        st.caption("קירוב: מניח שהכמות הנוכחית של כל אחזקה הוחזקה לאורך כל התקופה (אין תיעוד תאריכי "
                   "רכישה היסטוריים) ושהשער הנוכחי דולר-שקל חל על כל הטווח. מיועד למגמה כללית, לא "
                   "לביצועים מדויקים.")

    st.markdown("#### התיקים שלך")
    for card in portfolio_cards:
        p_card = card["portfolio"]
        card_label = risk_profile.risk_label(p_card["risk_score"] or 6)
        with st.container(border=True):
            html(f"**{p_card['name']}** &nbsp;·&nbsp; {'ארה\"ב 🇺🇸' if p_card['market']=='US' else 'ת\"א 🇮🇱'} "
                 f"&nbsp;·&nbsp; סיכון: {card_label} &nbsp;·&nbsp; אופק: {risk_profile.horizon_label(p_card.get('time_horizon', 'medium'))}")
            card_gain_color = _PALETTE["buy"] if card["total_gain"] >= 0 else _PALETTE["risk"]
            html(f"שווי אחזקות: {fmt_money(card['current_value'], p_card['currency'])} &nbsp;|&nbsp; "
                 f"רווח: {fmt_money(card['total_gain'], p_card['currency'], color=card_gain_color)} "
                 f"&nbsp;|&nbsp; {len(card['holdings'])} אחזקות")
            if card["sectors"]:
                sector_str = ", ".join(f"{s}: {pct}%" for s, pct in sorted(card["sectors"].items(), key=lambda x: -x[1])[:4])
                html(f'<div class="muted">פיזור: {sector_str}</div>')

    st.markdown("---")

    # ============ חלק ב׳: פרטי התיק הפעיל (מה שכבר היה כאן) ============
    st.markdown(f"### פרטי התיק הפעיל - {active_portfolio['name']}")
    st.markdown(f"אחזקות ופרופיל הסיכון של **{active_portfolio['name']}**.")

    holdings = database.get_holdings(active_portfolio_id)
    currency = active_portfolio["currency"]

    current_prices = {}
    for h in holdings:
        try:
            hist = yahoo.get_price_history(h["ticker"], period="5d")
            current_prices[h["ticker"]] = float(hist["Close"].iloc[-1])
        except Exception:
            continue

    # --- 1. הרכב התיק - ראשון וגלוי, לא מוסתר. טבלה אחת מאוחדת: הוספה + עריכה + הסרה ---
    st.markdown("#### ממה בנוי התיק שלך")
    st.caption("הוסף שורה חדשה (טיקר ריק בתחתית הטבלה), ערוך כמות/מחיר בכל שורה קיימת, או מחק שורה "
               "עם סמל הפח - ואז לחץ 'שמור שינויים'. הסקטור ימולא אוטומטית לשורות חדשות.")

    base_columns = ["ticker", "shares", "avg_cost", "sector"]
    holdings_df = pd.DataFrame(holdings)[base_columns] if holdings else pd.DataFrame(columns=base_columns)
    holdings_df.columns = ["טיקר", "כמות יחידות", "מחיר קנייה ממוצע", "סקטור"]

    edited_df = st.data_editor(
        holdings_df, use_container_width=True, hide_index=True, num_rows="dynamic", key="holdings_editor",
        disabled=["סקטור"],
        column_config={
            "כמות יחידות": st.column_config.NumberColumn(min_value=0.0, step=1.0, format="%.2f"),
            "מחיר קנייה ממוצע": st.column_config.NumberColumn(min_value=0.0, step=0.1, format="%.2f"),
        },
    )

    if st.button("💾 שמור שינויים באחזקות", use_container_width=True, type="primary"):
        original_tickers = {h["ticker"] for h in holdings}
        edited_tickers = set()
        for _, row in edited_df.iterrows():
            ticker = str(row["טיקר"]).strip().upper()
            if not ticker or ticker == "NAN":
                continue
            edited_tickers.add(ticker)
            sector = row.get("סקטור")
            if not sector or (isinstance(sector, float) and pd.isna(sector)):
                try:
                    sector = yahoo.get_fundamentals(ticker).get("sector")
                except Exception:
                    sector = None
            database.upsert_holding(active_portfolio_id, ticker, row["כמות יחידות"], row["מחיר קנייה ממוצע"], sector)
        for removed_ticker in original_tickers - edited_tickers:
            database.remove_holding(active_portfolio_id, removed_ticker)
        st.success("השינויים נשמרו.")
        st.rerun()

    # --- 2. פיזור סקטוריאלי - תמיד מסתכם ל-100% (אחוז מתוך מה שבפועל מוחזק, לא מכלל ההון) ---
    st.markdown("#### פיזור סקטוריאלי בתיק")
    holdings_sectors = portfolio_calc.sector_exposure_of_holdings(holdings, current_prices)
    if holdings_sectors:
        for sector_name, pct in sorted(holdings_sectors.items(), key=lambda x: -x[1]):
            st.markdown(f"**{sector_name}**: {pct}%")
        total_pct = round(sum(holdings_sectors.values()), 1)
        st.caption(f"סה\"כ: {total_pct}% (עשוי לסטות במעט מ-100% בגלל עיגול)")

        sector_df = pd.DataFrame([{"סקטור": s, "אחוז": pct} for s, pct in holdings_sectors.items()])
        sector_chart = alt.Chart(sector_df).mark_bar(color=_PALETTE["tactical"], cornerRadiusEnd=6).encode(
            x=alt.X("אחוז:Q", title=None, axis=alt.Axis(labelColor=_PALETTE["muted"])),
            y=alt.Y("סקטור:N", sort="-x", title=None,
                    axis=alt.Axis(labelColor=_PALETTE["text"], labelLimit=200, labelFontSize=13,
                                  labelPadding=6, ticks=False, domain=False)),
            tooltip=[alt.Tooltip("סקטור:N"), alt.Tooltip("אחוז:Q", format=".1f")],
        ).properties(height=36 * len(sector_df)).configure_view(strokeWidth=0).configure(background="transparent")
        st.altair_chart(sector_chart, use_container_width=True)
    else:
        st.caption("אין עדיין אחזקות לחישוב פיזור סקטוריאלי.")

    # --- 3. כרטיס שווי/רווח (בלי מס - זה עבר לטאב 'סקירה כללית' בלבד) ---
    with st.container(border=True):
        holdings_value = portfolio_calc.current_portfolio_value(holdings, current_prices)
        cost_basis = sum(h["shares"] * h["avg_cost"] for h in holdings)
        gain = holdings_value - cost_basis

        c1, c2 = st.columns(2)
        c1.markdown(f'<div class="metric-num">{fmt_money(holdings_value, currency)}</div>'
                     f'<div class="muted">שווי אחזקות בפועל</div>', unsafe_allow_html=True)
        gain_color = _PALETTE["buy"] if gain >= 0 else _PALETTE["risk"]
        c2.markdown(f'<div class="metric-num">{fmt_money(gain, currency, color=gain_color)}</div>'
                     f'<div class="muted">רווח/הפסד</div>', unsafe_allow_html=True)

        st.markdown(f'<div class="muted">מתוך הון כולל מוגדר: {fmt_money(active_portfolio["total_capital"], currency)} '
                     f'&nbsp;|&nbsp; {len(holdings)} אחזקות</div>', unsafe_allow_html=True)

    st.markdown("---")
    with st.expander("⚙️ עדכון פרופיל סיכון", expanded=False):
        current_answers = {}
        import json as _json
        if active_portfolio.get("risk_answers_json"):
            try:
                current_answers = _json.loads(active_portfolio["risk_answers_json"])
            except Exception:
                current_answers = {}

        with st.form("update_risk_form"):
            new_answers = {}
            for q in risk_profile.RISK_QUESTIONS:
                labels = [o["label"] for o in q["options"]]
                default_idx = 0
                if q["key"] in current_answers:
                    for i, o in enumerate(q["options"]):
                        if o["score"] == current_answers[q["key"]]:
                            default_idx = i
                choice = st.selectbox(q["question"], labels, index=default_idx, key=f"edit_{q['key']}")
                new_answers[q["key"]] = next(o["score"] for o in q["options"] if o["label"] == choice)

            new_capital = st.number_input("הון כולל בתיק", min_value=0.0, value=float(active_portfolio["total_capital"]), step=1000.0)

            current_horizon_idx = next(
                (i for i, h in enumerate(risk_profile.TIME_HORIZON_OPTIONS) if h["key"] == active_portfolio.get("time_horizon", "medium")),
                1,
            )
            horizon_choice_edit = st.selectbox(
                "אופק ההשקעה", [h["label"] for h in risk_profile.TIME_HORIZON_OPTIONS],
                index=current_horizon_idx, key="edit_horizon",
            )
            new_horizon_edit = next(h["key"] for h in risk_profile.TIME_HORIZON_OPTIONS if h["label"] == horizon_choice_edit)

            if st.form_submit_button("עדכן פרופיל 💾", use_container_width=True):
                score = risk_profile.compute_score(new_answers)
                database.update_portfolio_risk_profile(active_portfolio_id, score, new_answers)
                database.update_portfolio_capital(active_portfolio_id, new_capital)
                database.update_portfolio_time_horizon(active_portfolio_id, new_horizon_edit)
                st.success(f"עודכן. רמת סיכון חדשה: {risk_profile.risk_label(score)} | אופק: {risk_profile.horizon_label(new_horizon_edit)}")
                st.rerun()

# --- טאב: ביצועים (של התיק הפעיל בלבד) ---
with tab_perf:
    st.markdown(f"בדוק אם ההמלצות שנשמרו לתיק **{active_portfolio['name']}** אכן צדקו, מול המחיר בפועל היום.")
    min_days = st.number_input("הערך המלצות שעברו לפחות כך הרבה ימים", min_value=1, value=14, step=1)
    if st.button("בדוק ביצועים 📈", use_container_width=True):
        summary = performance_calc.build_performance_summary(active_portfolio_id, int(min_days))
        if summary["total_evaluated"] == 0:
            st.info(summary["note"])
        else:
            c1, c2 = st.columns(2)
            c1.markdown(f'<div class="metric-num">{summary["total_evaluated"]}</div><div class="muted">המלצות שנבדקו</div>', unsafe_allow_html=True)
            c2.markdown(f'<div class="metric-num">{summary["overall_hit_rate_pct"]}%</div><div class="muted">אחוז הצלחה כולל</div>', unsafe_allow_html=True)
            for rec_type, stats in summary["by_recommendation_type"].items():
                st.markdown(f"**{_REC_HEBREW.get(rec_type, rec_type)}**: {stats['hit_rate_pct']}% הצלחה ({stats['count']} המלצות)")
            calibration = summary.get("calibration")
            if calibration:
                status = "✅ כן" if calibration["well_calibrated"] else "⚠ לא"
                st.markdown(f"**כיול ביטחון תקין?** {status}")
            st.markdown(f'<div class="simple-box">💬 בשפה פשוטה: '
                        f'{performance_calc.simple_summary_sentence(summary)}</div>', unsafe_allow_html=True)

# --- טאב: שיחה עם Claude, עם יכולת tool use להרצת ניתוח חי ---
_CHAT_TOOLS = [{
    "name": "analyze_stock",
    "description": ("מריץ ניתוח השקעות מלא עבור טיקר מניה בודד, בהקשר של התיק הפעיל, ומחזיר המלצה, "
                     "ציון ביטחון, הסבר, וסיכון מרכזי. השתמש בזה בכל פעם שהמשתמש שואל על מניה ספציפית."),
    "input_schema": {
        "type": "object",
        "properties": {"ticker": {"type": "string", "description": "סימול המניה, למשל AAPL"}},
        "required": ["ticker"],
    },
}]

with tab_chat:
    st.markdown(f"שיחה בהקשר של התיק **{active_portfolio['name']}**. אפשר לבקש \"נתח לי את NVDA\" - "
                "הצ'אט ירוץ בפועל ניתוח חי.")

    if DEMO_MODE:
        st.markdown('<div class="app-subtitle">🎬 שיחה חיה דורשת מפתח API אמיתי (לא זמין במצב דמו).</div>',
                    unsafe_allow_html=True)
    else:
        import anthropic as _anthropic_module

        @st.cache_resource
        def _get_chat_client():
            return _anthropic_module.Anthropic(api_key=config.ANTHROPIC_API_KEY)

        def _build_chat_system_prompt() -> str:
            holdings = database.get_holdings(active_portfolio_id)
            holdings_summary = (
                "; ".join(f"{h['ticker']}: {h['shares']} יחידות במחיר ממוצע {h['avg_cost']}" for h in holdings)
                if holdings else "אין אחזקות רשומות."
            )
            label = risk_profile.risk_label(active_portfolio["risk_score"] or 6)
            return (
                "אתה עוזר השקעות אישי ופרטי של המשתמש. זו שיחה לשימוש אישי בלבד, לא ייעוץ השקעות מוסדי. "
                "ענה בעברית תקנית ומדויקת דקדוקית, במשלב מקצועי אך חם וישיר - בלי חפירות מיותרות.\n\n"
                f"התיק הפעיל: '{active_portfolio['name']}' (שוק {active_portfolio['market']}, "
                f"רמת סיכון {label}).\nאחזקות נוכחיות: {holdings_summary}\n\n"
                "יש לך גישה לכלי analyze_stock שמריץ ניתוח חי אמיתי - השתמש בו בכל פעם שנדרש ניתוח "
                "על מניה ספציפית."
            )

        def _run_analyze_stock_tool(tool_input: dict) -> tuple[str, dict | None]:
            ticker = tool_input.get("ticker", "").strip().upper()
            try:
                report = run_full_analysis(ticker, portfolio_id=active_portfolio_id, source="chat")
                final = report["final"]
                summary = (
                    f"המלצה: {final.get('final_recommendation')}, ביטחון: {final.get('overall_confidence_score')}%. "
                    f"הסבר: {final.get('explanation')} סיכון מרכזי: {final.get('key_risk')}"
                )
                return summary, report
            except Exception as e:
                return f"שגיאה בהרצת הניתוח עבור {ticker}: {e}", None

        if "chat_history" not in st.session_state:
            st.session_state.chat_history = []
        if "api_messages" not in st.session_state:
            st.session_state.api_messages = []

        for msg in st.session_state.chat_history:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

        user_msg = st.chat_input("מה תרצה לשאול?")
        if user_msg:
            st.session_state.chat_history.append({"role": "user", "content": user_msg})
            st.session_state.api_messages.append({"role": "user", "content": user_msg})
            with st.chat_message("user"):
                st.markdown(user_msg)

            with st.chat_message("assistant"):
                reports_to_render = []
                with st.spinner("חושב..."):
                    try:
                        client = _get_chat_client()
                        response = client.messages.create(
                            model=config.MODEL_SYNTHESIS, max_tokens=1500,
                            system=_build_chat_system_prompt(),
                            messages=st.session_state.api_messages, tools=_CHAT_TOOLS,
                        )
                        tool_use_blocks = [b for b in response.content if getattr(b, "type", None) == "tool_use"]

                        if tool_use_blocks:
                            st.session_state.api_messages.append({"role": "assistant", "content": response.content})
                            tool_result_blocks = []
                            for block in tool_use_blocks:
                                summary, report = _run_analyze_stock_tool(block.input)
                                if report:
                                    reports_to_render.append(report)
                                tool_result_blocks.append({"type": "tool_result", "tool_use_id": block.id, "content": summary})
                            st.session_state.api_messages.append({"role": "user", "content": tool_result_blocks})

                            followup = client.messages.create(
                                model=config.MODEL_SYNTHESIS, max_tokens=1500,
                                system=_build_chat_system_prompt(),
                                messages=st.session_state.api_messages, tools=_CHAT_TOOLS,
                            )
                            reply = "".join(b.text for b in followup.content if getattr(b, "type", "text") == "text")
                            st.session_state.api_messages.append({"role": "assistant", "content": followup.content})
                        else:
                            reply = "".join(b.text for b in response.content if getattr(b, "type", "text") == "text")
                            st.session_state.api_messages.append({"role": "assistant", "content": response.content})
                    except Exception as e:
                        reply = f"שגיאה בשיחה: {e}"

                st.markdown(reply)
                for report in reports_to_render:
                    render_recommendation_card(report, portfolio_id=active_portfolio_id,
                                                currency=active_portfolio["currency"])

            st.session_state.chat_history.append({"role": "assistant", "content": reply})

        if st.session_state.chat_history and st.button("🗑 נקה שיחה"):
            st.session_state.chat_history = []
            st.session_state.api_messages = []
            st.rerun()
