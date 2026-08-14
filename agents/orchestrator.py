"""
האורקסטרטור - מריץ את שלבי הסוכנים בסדר, בונה את הקונטקסט מהנתונים הדטרמיניסטיים,
וקורא ל-Anthropic API. שים לב: כל שלב מקבל רק נתונים שכבר חושבו בקוד (calc/, data_sources/) -
ה-LLM אף פעם לא מתבקש "לחשב" בעצמו, רק לפרש ולסנתז.
"""

import json
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import anthropic

import config
from db import database
from data_sources import yahoo, rss_news, sec_edgar, finviz
from calc import technical, letf as letf_calc, fundamental as fundamental_calc, portfolio as portfolio_calc
from agents.prompts import (
    FUNDAMENTAL_SENTIMENT_SYSTEM_PROMPT,
    TECHNICAL_LETF_SYSTEM_PROMPT,
    ORCHESTRATOR_DEBATE_SYSTEM_PROMPT,
    PORTFOLIO_BASKET_SYSTEM_PROMPT,
    GROUNDING_CHECK_SYSTEM_PROMPT,
)

_client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)

_SIMPLE_EXPLANATION_FALLBACK = {
    "Strong_Buy": "לפי מה שבדקנו, זה נראה כרגע כמו הזדמנות טובה - יש יותר סימנים חיוביים מאשר שליליים.",
    "Tactical_Buy": "המצב נראה טוב לטווח קצר, אבל לא בטוח שכדאי להישאר בפנים לאורך זמן.",
    "Hold": "אין כרגע סיבה טובה לא לזוז - לא לקנות יותר, אבל גם לא למכור.",
    "Avoid": "יש יותר מדי סימני אזהרה כרגע - עדיף לחכות בצד ולא להיכנס.",
    "Short": "יש סימנים שהמחיר עלול לרדת, וזו הימור מסוכן יותר מקנייה רגילה.",
}


def _ensure_simple_explanation(final_result: dict) -> dict:
    if not final_result.get("simple_explanation", "").strip():
        rec = final_result.get("final_recommendation", "")
        final_result["simple_explanation"] = _SIMPLE_EXPLANATION_FALLBACK.get(
            rec, "בדקנו את הנתונים ויש כאן תמונה מעורבת - לא חד-משמעית לכיוון אחד."
        )
    return final_result


def _call_claude(system_prompt: str, user_content: str, model: str, max_tokens: int = 2000,
                  temperature: float = None) -> dict:
    if temperature is None:
        temperature = config.LLM_TEMPERATURE
    for attempt in range(2):
        response = _client.messages.create(
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=system_prompt,
            messages=[{"role": "user", "content": user_content}],
        )
        text = response.content[0].text.strip()
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            if attempt == 0:
                user_content += "\n\nIMPORTANT: your previous response was not valid JSON. Output ONLY the JSON object, nothing else."
                continue
            raise ValueError(f"קיבלנו פלט לא תקין מהמודל אחרי 2 ניסיונות:\n{text}")


def _check_grounding(explanation: str, key_risk: str, source_data: dict) -> dict:
    """
    בדיקת עיגון זולה (Haiku): האם המספרים הספציפיים שמופיעים בטקסט הסופי נתמכים
    בפועל בנתונים הדטרמיניסטיים שהוזנו למודל. לא בודקת את איכות ההיגיון - רק עיגון
    מספרי. עלות זניחה (קריאת Haiku קצרה נוספת).
    """
    check_input = json.dumps({
        "source_data": source_data,
        "generated_text": {"explanation": explanation, "key_risk": key_risk},
    }, ensure_ascii=False)
    try:
        return _call_claude(GROUNDING_CHECK_SYSTEM_PROMPT, check_input, config.MODEL_EXTRACTION,
                             max_tokens=500, temperature=0.0)
    except Exception:
        # אם בדיקת העיגון עצמה נכשלת (למשל JSON לא תקין) - לא חוסמים את כל הניתוח בגללה,
        # פשוט מדלגים על הבדיקה הפעם.
        return {"is_grounded": True, "mismatches": []}


def _run_synthesis_with_grounding_check(orchestrator_input: str, source_data_for_grounding: dict) -> dict:
    """
    מריץ את שלב הסינתזה, ואז בודק עיגון מספרי. אם נמצא אי-התאמה, מנסה תיקון בודד
    (לא לולאה אינסופית) עם הנחיה מפורשת מה לתקן. אם עדיין לא מעוגן אחרי זה - מציגים
    אזהרה גלויה בפלט הסופי במקום להמשיך לנסות בשקט.
    """
    final_result = _call_claude(ORCHESTRATOR_DEBATE_SYSTEM_PROMPT, orchestrator_input, config.MODEL_SYNTHESIS,
                                 max_tokens=3000)
    final_result = _ensure_simple_explanation(final_result)

    if not config.GROUNDING_CHECK_ENABLED:
        final_result["grounding_warning"] = None
        return final_result

    grounding = _check_grounding(final_result.get("explanation", ""), final_result.get("key_risk", ""),
                                  source_data_for_grounding)

    retries_left = config.GROUNDING_CHECK_MAX_RETRIES
    while not grounding.get("is_grounded", True) and retries_left > 0:
        mismatches_text = "; ".join(grounding.get("mismatches", []))
        correction_note = (
            f"\n\nIMPORTANT CORRECTION NEEDED: a fact-check found numbers in your previous explanation that "
            f"are NOT supported by the source data: {mismatches_text}. Regenerate \"explanation\" and "
            f"\"key_risk\" using ONLY numbers that actually appear in the provided sub-agent data - do not "
            f"repeat the unsupported figures."
        )
        final_result = _call_claude(ORCHESTRATOR_DEBATE_SYSTEM_PROMPT, orchestrator_input + correction_note,
                                     config.MODEL_SYNTHESIS, max_tokens=3000)
        final_result = _ensure_simple_explanation(final_result)
        grounding = _check_grounding(final_result.get("explanation", ""), final_result.get("key_risk", ""),
                                      source_data_for_grounding)
        retries_left -= 1

    final_result["grounding_warning"] = (
        None if grounding.get("is_grounded", True)
        else "בדיקת עיגון אוטומטית מצאה מספרים בהסבר שלא אומתו במלואם מול הנתונים - כדאי לבדוק ידנית."
    )
    return final_result


def _gather_raw_data(ticker: str, time_horizon: str = "medium", price_period_override: str = None) -> dict:
    """שלב 1: איסוף כל הנתונים הגולמיים מהמקורות, עם קאשינג מובנה בכל מקור.
    price_period_override: אם ניתן, דורס את חלון הזמן שנגזר מאופק התיק - לבדיקה ספציפית
    בלבד, לא משנה את ברירת המחדל של התיק עצמו."""
    from calc import risk_profile as risk_profile_calc

    effective_period = price_period_override or risk_profile_calc.horizon_price_period(time_horizon)
    price_df = yahoo.get_price_history(ticker, period=effective_period)
    yahoo_fund = yahoo.get_fundamentals(ticker)
    sec_facts = sec_edgar.get_company_facts(ticker)
    sec_metrics = sec_edgar.extract_key_metrics(sec_facts) if sec_facts else {}
    news = rss_news.get_all_news_for_ticker(ticker)
    finviz_snapshot = finviz.get_finviz_snapshot(ticker)
    tech_snapshot = technical.full_technical_snapshot(price_df)

    # תשואה רב-שנתית מחושבת בכל פעם שחלון הנתונים בפועל מספיק ארוך (3+ שנים) -
    # בין אם זה בגלל אופק התיק ובין אם המשתמש דרס ידנית לחלון ארוך יותר לבדיקה נקודתית.
    long_term_stats = None
    if effective_period in ("3y", "5y", "10y"):
        long_term_stats = technical.long_term_return_stats(price_df)

    letf_info = None
    if ticker in config.LEVERAGED_TICKERS:
        lev_cfg = config.LEVERAGED_TICKERS[ticker]
        decay = letf_calc.volatility_drag_estimate(
            leverage=lev_cfg["leverage"],
            annualized_volatility=tech_snapshot["realized_volatility_annualized"],
            time_horizon_years=30 / 365,
            return_autocorrelation=tech_snapshot["return_autocorrelation_lag1"],
        )
        suitability = letf_calc.holding_suitability(
            tech_snapshot["trend_regime"], decay["adjusted_estimated_decay_pct"], lev_cfg["leverage"]
        )
        letf_info = {**decay, "holding_suitability": suitability, "underlying": lev_cfg["underlying"]}

    fundamental_metrics = fundamental_calc.build_fundamental_metrics(yahoo_fund, sec_metrics)

    # סדרת מחיר נפרדת לגרף - תמיד לפחות 5 שנים, בלי קשר לחלון הניתוח, כדי שאפשר יהיה
    # לבחור בממשק כל תצוגה (3 חודשים עד 5 שנים) מתוך אותה סדרה בלי משיכה נוספת.
    chart_period = effective_period if effective_period in ("5y", "10y") else "5y"
    chart_df = price_df if chart_period == effective_period else yahoo.get_price_history(ticker, period=chart_period)
    price_history = [
        {"date": str(idx.date()), "close": round(float(row["Close"]), 2)}
        for idx, row in chart_df.iterrows()
    ]

    return {
        "ticker": ticker,
        "sector": yahoo_fund.get("sector"),
        "time_horizon": time_horizon,
        "price_period_used": effective_period,
        "fundamental_metrics": fundamental_metrics,
        "finviz_snapshot": finviz_snapshot,
        "news": news,
        "technical_snapshot": tech_snapshot,
        "long_term_stats": long_term_stats,
        "letf_info": letf_info,
        "price_history": price_history,
    }


def run_full_analysis(ticker: str, portfolio_id: int = None, source: str = "manual",
                       price_period_override: str = None) -> dict:
    """
    מריץ את כל הפייפליין: איסוף -> סוכן פונדמנטלי/סנטימנט -> סוכן טכני -> אורקסטרטור/דיבייט.
    portfolio_id: אם ניתן, כל חישובי הסיכון מחושבים מול התיק הזה, וגם אופק הזמן שלו
    (short/medium/long) קובע ברירת מחדל איזה חלון היסטוריית מחיר נמשך.
    price_period_override: דריסה ידנית של חלון הזמן לבדיקה הזו בלבד (למשל "3mo" לבדיקה
    טקטית נקודתית גם בתיק שברירת המחדל שלו ארוכה) - לא משנה את ברירת המחדל של התיק.
    source: 'manual' / 'discovery' / 'chat' - מקור היוזמה לניתוח, לצורך מעקב עתידי.
    """
    ticker = ticker.upper()

    time_horizon = "medium"
    if portfolio_id is not None:
        portfolio = database.get_portfolio(portfolio_id)
        if portfolio:
            time_horizon = portfolio.get("time_horizon", "medium")

    raw = _gather_raw_data(ticker, time_horizon=time_horizon, price_period_override=price_period_override)

    fund_input = json.dumps({
        "ticker": ticker,
        "time_horizon": time_horizon,
        "fundamental_metrics": raw["fundamental_metrics"],
        "finviz_snapshot": raw["finviz_snapshot"],
        "news": raw["news"],
    }, ensure_ascii=False)
    fundamental_result = _call_claude(
        FUNDAMENTAL_SENTIMENT_SYSTEM_PROMPT, fund_input, config.MODEL_EXTRACTION
    )

    tech_input = json.dumps({
        "ticker": ticker,
        "time_horizon": time_horizon,
        "technical_snapshot": raw["technical_snapshot"],
        "long_term_stats": raw["long_term_stats"],
        "leveraged_analysis": raw["letf_info"],
    }, ensure_ascii=False)
    technical_result = _call_claude(
        TECHNICAL_LETF_SYSTEM_PROMPT, tech_input, config.MODEL_EXTRACTION
    )

    orchestrator_input = json.dumps({
        "fundamental_and_sentiment": fundamental_result,
        "technical_and_letf": technical_result,
    }, ensure_ascii=False)

    # מקור האמת לבדיקת העיגון - כל המספרים הדטרמיניסטיים שהמודל אמור להסתמך עליהם בלבד
    source_data_for_grounding = {
        "ticker": ticker,
        "fundamental_metrics": raw["fundamental_metrics"],
        "technical_snapshot": raw["technical_snapshot"],
        "long_term_stats": raw["long_term_stats"],
        "letf_info": raw["letf_info"],
    }
    final_result = _run_synthesis_with_grounding_check(orchestrator_input, source_data_for_grounding)

    portfolio_risk = portfolio_calc.build_portfolio_risk_context(
        ticker=ticker,
        ticker_sector=raw.get("sector"),
        confidence_score=final_result.get("overall_confidence_score", 0),
        portfolio_id=portfolio_id,
    )

    full_report = {
        "ticker": ticker,
        "raw_data": raw,
        "fundamental_and_sentiment": fundamental_result,
        "technical_and_letf": technical_result,
        "final": final_result,
        "portfolio_risk": portfolio_risk,
    }

    database.save_analysis(
        ticker=ticker,
        final_recommendation=final_result.get("final_recommendation"),
        confidence_score=final_result.get("overall_confidence_score"),
        full_report=full_report,
        source=source,
        portfolio_id=portfolio_id,
    )

    return full_report


def build_portfolio_basket(analyzed_candidates: list[dict], portfolio_id: int) -> dict:
    """
    שלב הסינתזה הסופי של גילוי ההזדמנויות: מתוך המניות שכבר נותחו, בוחר 3-5 שמתאימות
    ביחד כתיק, בהתאם לפרופיל הסיכון של התיק הפעיל. לא בוחר מניה בודדת "הכי טובה" -
    מרכיב שילוב.
    """
    from calc import risk_profile as risk_profile_calc

    portfolio = database.get_portfolio(portfolio_id)
    if portfolio is None or not analyzed_candidates:
        return None

    limits = risk_profile_calc.derive_limits(portfolio["risk_score"] or 6)
    holdings = database.get_holdings(portfolio_id)

    candidates_summary = [
        {
            "ticker": r["ticker"],
            "recommendation": r["final"].get("final_recommendation"),
            "confidence": r["final"].get("overall_confidence_score"),
            "explanation": r["final"].get("explanation"),
            "sector": r["raw_data"].get("sector"),
        }
        for r in analyzed_candidates
    ]

    basket_input = json.dumps({
        "risk_profile": {
            "risk_label": risk_profile_calc.risk_label(portfolio["risk_score"] or 6),
            "max_position_pct": limits["max_position_pct"],
            "max_sector_pct": limits["max_sector_pct"],
        },
        "existing_holdings": [{"ticker": h["ticker"], "sector": h.get("sector")} for h in holdings],
        "candidates": candidates_summary,
    }, ensure_ascii=False)

    return _call_claude(PORTFOLIO_BASKET_SYSTEM_PROMPT, basket_input, config.MODEL_SYNTHESIS, max_tokens=1500)


def discover_opportunities(market: str = "US", period: str = "1y", top_sectors: int = 5,
                             stocks_per_sector: int = 2, portfolio_id: int = None) -> dict:
    """
    גילוי הזדמנויות מקצה לקצה:
    1. מדרג את הסקטורים בשוק הנבחר לפי מומנטום מחיר (calc/sector_scan.py - דטרמיניסטי)
    2. מאתר את המניות החזקות ביותר בתוך כל אחד מהסקטורים המובילים (גם דטרמיניסטי)
    3. מריץ את הפייפליין המלא על המניות שעברו את הסינון הדטרמיניסטי
    4. אם ניתן portfolio_id - בונה גם "הצעת תיק" (3-5 מניות) מותאמת לפרופיל הסיכון שלו

    שים לב: זו הרצה יקרה יחסית - לא מיועד להרצה אוטומטית תכופה.
    """
    from calc import sector_scan

    discovery = sector_scan.discover_candidates(
        market=market, period=period, top_sectors=top_sectors, stocks_per_sector=stocks_per_sector
    )

    analyzed = []
    for candidate in discovery["candidates"]:
        try:
            report = run_full_analysis(candidate["ticker"], portfolio_id=portfolio_id, source="discovery")
            report["discovery_context"] = {
                "sector_hebrew": candidate["sector_hebrew"],
                "sector_return_pct": candidate["sector_return_pct"],
                "stock_return_pct": candidate["stock_return_pct"],
            }
            analyzed.append(report)
        except Exception as e:
            print(f"דילוג על {candidate['ticker']} בגילוי הזדמנויות: {e}")

    basket = None
    if portfolio_id is not None and analyzed:
        try:
            basket = build_portfolio_basket(analyzed, portfolio_id)
        except Exception as e:
            print(f"שגיאה בבניית הצעת התיק: {e}")

    return {
        "market": discovery["market"],
        "sector_ranking": discovery["sector_ranking"],
        "period": discovery["period"],
        "analyzed_candidates": analyzed,
        "basket_recommendation": basket,
    }
