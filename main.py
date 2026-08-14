"""
נקודת כניסה ראשית לסוכן ההשקעות האישי - ארכיטקטורת ריבוי תיקים.

שימוש עיקרי:
    python main.py portfolio create              # יצירת תיק חדש (אינטראקטיבי)
    python main.py portfolio list                # רשימת כל התיקים
    python main.py discover --portfolio 1         # גילוי הזדמנויות עבור תיק מסוים
    python main.py analyze AAPL --portfolio 1      # בדיקת מניה בודדת
    python main.py performance --portfolio 1
"""

import sys
import argparse

import config
from db import database
from data_sources import yahoo
from calc import risk_profile, performance as performance_calc, portfolio as portfolio_calc
from agents.orchestrator import run_full_analysis, discover_opportunities

RTL = "\u200f"


def _rtl(text: str) -> str:
    return f"{RTL}{text}"


RECOMMENDATION_HEBREW = {
    "Strong_Buy": "קנייה חזקה", "Tactical_Buy": "קנייה טקטית", "Hold": "החזקה",
    "Avoid": "הימנעות", "Short": "שורט",
}


def print_report(report: dict):
    final = report["final"]
    ticker = report["ticker"]
    rec_key = final.get("final_recommendation", "")
    rec_hebrew = RECOMMENDATION_HEBREW.get(rec_key, rec_key)
    confidence = final.get("overall_confidence_score")

    print("\n" + "─" * 50)
    print(_rtl(f"  {ticker}   |   {rec_hebrew}   |   ביטחון: {confidence}%"))
    print("─" * 50)
    print(_rtl(final.get("explanation", "")))

    key_risk = final.get("key_risk")
    if key_risk:
        print(_rtl(f"⚠ סיכון מרכזי: {key_risk}"))

    if final.get("grounding_warning"):
        print(_rtl(f"🔍 {final['grounding_warning']}"))

    letf_info = report["raw_data"].get("letf_info")
    if letf_info:
        print(_rtl(f"⚠ מכשיר ממונף (x{letf_info['leverage_factor']}) - שחיקה משוערת: "
                    f"{letf_info['adjusted_estimated_decay_pct']}%"))

    portfolio_risk = report.get("portfolio_risk", {})
    if portfolio_risk.get("has_active_portfolio"):
        sizing = portfolio_risk.get("position_sizing_recommendation", {})
        print(_rtl(f"💰 גודל פוזיציה מומלץ: {sizing.get('recommended_position_pct', 0)}% "
                    f"(כ-{sizing.get('recommended_position_amount', 0):,.0f})"))
        if sizing.get("sector_concentration_warning"):
            print(_rtl(f"⚠ {sizing['sector_concentration_warning']}"))

    simple = final.get("simple_explanation")
    if simple:
        print(_rtl(f"\n💬 בשפה פשוטה: {simple}"))
    print()


def _ask_risk_questions() -> dict:
    """שאלון סיכון אינטראקטיבי ב-CLI."""
    answers = {}
    for q in risk_profile.RISK_QUESTIONS:
        print(f"\n{q['question']}")
        for i, opt in enumerate(q["options"], 1):
            print(f"  {i}. {opt['label']}")
        while True:
            choice = input("בחר מספר: ").strip()
            if choice.isdigit() and 1 <= int(choice) <= len(q["options"]):
                answers[q["key"]] = q["options"][int(choice) - 1]["score"]
                break
            print("בחירה לא תקינה, נסה שוב.")
    return answers


def cmd_portfolio(args):
    if args.portfolio_action == "create":
        name = input("שם התיק: ").strip()
        market = ""
        while market not in ("US", "TA"):
            market = input("שוק (US / TA): ").strip().upper()
        currency = "$" if market == "US" else "₪"
        capital = float(input(f"הון כולל בתיק ({currency}): ").strip())

        print("\nאופק ההשקעה בתיק (קובע איך המערכת מנתחת - טווח קצר מתמקד בטכני/חדשות, "
              "טווח ארוך מתמקד בתשואה רב-שנתית ומתעלם מרעש קצר טווח):")
        for i, h in enumerate(risk_profile.TIME_HORIZON_OPTIONS, 1):
            print(f"  {i}. {h['label']}")
        while True:
            choice = input("בחר מספר: ").strip()
            if choice.isdigit() and 1 <= int(choice) <= len(risk_profile.TIME_HORIZON_OPTIONS):
                time_horizon = risk_profile.TIME_HORIZON_OPTIONS[int(choice) - 1]["key"]
                break
            print("בחירה לא תקינה, נסה שוב.")

        print("\nכעת כמה שאלות לקביעת פרופיל הסיכון של התיק:")
        answers = _ask_risk_questions()
        score = risk_profile.compute_score(answers)
        portfolio_id = database.create_portfolio(name, market, currency, capital, score, answers, time_horizon)
        limits = risk_profile.derive_limits(score)
        print(f"\n✅ תיק '{name}' נוצר (מזהה: {portfolio_id}). רמת סיכון: {risk_profile.risk_label(score)} | "
              f"אופק: {risk_profile.horizon_label(time_horizon)}")
        print(f"   תקרת פוזיציה: {limits['max_position_pct']}% | תקרת סקטור: {limits['max_sector_pct']}%")

    elif args.portfolio_action == "list":
        portfolios = database.get_all_portfolios()
        if not portfolios:
            print(_rtl("אין תיקים עדיין. צור אחד עם: python main.py portfolio create"))
            return
        for p in portfolios:
            label = risk_profile.risk_label(p["risk_score"] or 6)
            horizon = risk_profile.horizon_label(p.get("time_horizon", "medium"))
            print(_rtl(f"  [{p['id']}] {p['name']} | שוק: {p['market']} | הון: {p['total_capital']:,.0f}"
                        f"{p['currency']} | סיכון: {label} | אופק: {horizon}"))

    elif args.portfolio_action == "risk-profile":
        portfolio = database.get_portfolio(args.id)
        if not portfolio:
            print(_rtl(f"תיק {args.id} לא נמצא."))
            return
        print(f"\nעדכון פרופיל סיכון עבור '{portfolio['name']}':")
        answers = _ask_risk_questions()
        score = risk_profile.compute_score(answers)
        database.update_portfolio_risk_profile(args.id, score, answers)
        print(f"\n✅ עודכן. רמת סיכון חדשה: {risk_profile.risk_label(score)}")

    elif args.portfolio_action == "delete":
        database.delete_portfolio(args.id)
        print(_rtl(f"תיק {args.id} נמחק."))


def cmd_holdings(args):
    if args.holdings_action == "add":
        try:
            sector = yahoo.get_fundamentals(args.ticker).get("sector")
        except Exception:
            sector = None
        database.upsert_holding(args.portfolio, args.ticker, args.shares, args.avg_cost, sector)
        print(_rtl(f"נוסף/עודכן בתיק {args.portfolio}: {args.ticker.upper()} - {args.shares} יחידות "
                    f"במחיר ממוצע {args.avg_cost} (סקטור: {sector or 'לא זוהה'})"))
    elif args.holdings_action == "remove":
        database.remove_holding(args.portfolio, args.ticker)
        print(_rtl(f"הוסר מתיק {args.portfolio}: {args.ticker.upper()}"))
    elif args.holdings_action == "list":
        holdings = database.get_holdings(args.portfolio)
        if not holdings:
            print(_rtl("אין אחזקות בתיק הזה."))
            return
        for h in holdings:
            print(_rtl(f"  {h['ticker']}: {h['shares']} יחידות @ {h['avg_cost']} "
                        f"(סקטור: {h.get('sector') or 'לא ידוע'})"))


def cmd_discover(args):
    print(f"סורק סקטורים בשוק {args.market} (תקופה: {args.period})...")
    result = discover_opportunities(market=args.market, period=args.period, top_sectors=args.sectors,
                                     stocks_per_sector=args.per_sector, portfolio_id=args.portfolio)
    print("\n" + "─" * 50)
    print(_rtl(f"  {args.sectors} הסקטורים המובילים בשוק {result['market']} (תקופה: {result['period']})"))
    print("─" * 50)
    for s in result["sector_ranking"]:
        print(_rtl(f"  {s['sector_hebrew']}: {s['return_pct']:+.1f}%"))

    print(_rtl("\n  מניות מומלצות לבדיקה:"))
    for report in result["analyzed_candidates"]:
        ctx = report.get("discovery_context", {})
        print(_rtl(f"\n  [{ctx.get('sector_hebrew')}] תשואת מניה: {ctx.get('stock_return_pct'):+.1f}%"))
        print_report(report)

    if result.get("basket_recommendation"):
        basket = result["basket_recommendation"]
        print("\n" + "═" * 50)
        print(_rtl(f"  🎯 הצעת תיק: {', '.join(basket.get('selected_tickers', []))}"))
        print("═" * 50)
        print(_rtl(basket.get("rationale", "")))
        print(_rtl(f"\n💬 בשפה פשוטה: {basket.get('simple_explanation', '')}"))


def cmd_performance(args):
    summary = performance_calc.build_performance_summary(args.portfolio, args.min_days)
    print("\n" + "─" * 50)
    print(_rtl(f"  בדיקת ביצועים - תיק {args.portfolio} (המלצות בנות {args.min_days}+ ימים)"))
    print("─" * 50)
    if summary["total_evaluated"] == 0:
        print(_rtl(summary["note"]))
        return
    print(_rtl(f"סה\"כ המלצות: {summary['total_evaluated']} | אחוז הצלחה: {summary['overall_hit_rate_pct']}%"))
    print(_rtl(f"\n💬 {performance_calc.simple_summary_sentence(summary)}"))


def main():
    parser = argparse.ArgumentParser(description="סוכן השקעות אישי - ריבוי תיקים")
    subparsers = parser.add_subparsers(dest="command")

    p_portfolio = subparsers.add_parser("portfolio", help="ניהול תיקים")
    p_portfolio_sub = p_portfolio.add_subparsers(dest="portfolio_action", required=True)
    p_portfolio_sub.add_parser("create", help="צור תיק חדש")
    p_portfolio_sub.add_parser("list", help="הצג את כל התיקים")
    p_rp = p_portfolio_sub.add_parser("risk-profile", help="עדכן פרופיל סיכון של תיק")
    p_rp.add_argument("id", type=int)
    p_del = p_portfolio_sub.add_parser("delete", help="מחק תיק")
    p_del.add_argument("id", type=int)

    p_holdings = subparsers.add_parser("holdings", help="ניהול אחזקות בתיק")
    p_holdings.add_argument("--portfolio", type=int, required=True, help="מזהה התיק")
    p_holdings_sub = p_holdings.add_subparsers(dest="holdings_action", required=True)
    p_add = p_holdings_sub.add_parser("add")
    p_add.add_argument("ticker")
    p_add.add_argument("shares", type=float)
    p_add.add_argument("avg_cost", type=float)
    p_remove = p_holdings_sub.add_parser("remove")
    p_remove.add_argument("ticker")
    p_holdings_sub.add_parser("list")

    p_discover = subparsers.add_parser("discover", help="גלה סקטורים מובילים ומניות חמות בתוכם")
    p_discover.add_argument("--market", choices=["US", "TA"], default="US")
    p_discover.add_argument("--period", default="1y")
    p_discover.add_argument("--sectors", type=int, default=5)
    p_discover.add_argument("--per-sector", type=int, default=2)
    p_discover.add_argument("--portfolio", type=int, default=None)

    p_analyze = subparsers.add_parser("analyze", help="נתח מניה בודדת")
    p_analyze.add_argument("ticker")
    p_analyze.add_argument("--portfolio", type=int, default=None)

    p_perf = subparsers.add_parser("performance", help="בדוק ביצועים בפועל של המלצות עבר")
    p_perf.add_argument("--portfolio", type=int, required=True)
    p_perf.add_argument("--min-days", type=int, default=14)

    args = parser.parse_args()
    database.init_db()

    if not config.ANTHROPIC_API_KEY and args.command in ("discover", "analyze"):
        print("שגיאה: לא הוגדר משתנה סביבה ANTHROPIC_API_KEY.")
        sys.exit(1)

    if args.command == "portfolio":
        cmd_portfolio(args)
    elif args.command == "holdings":
        cmd_holdings(args)
    elif args.command == "discover":
        cmd_discover(args)
    elif args.command == "analyze":
        report = run_full_analysis(args.ticker, portfolio_id=args.portfolio,
                                    source="manual")
        print_report(report)
    elif args.command == "performance":
        cmd_performance(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
