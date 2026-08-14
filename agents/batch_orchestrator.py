"""
אורקסטרטור במצב Batch - מיועד לריצה על כמה טיקרים בבת אחת בעלות מוזלת (50%), למשל
עיבוד מועמדות רבות מגילוי הזדמנויות, לא לבדיקה אד-הוק מיידית.

חשוב להבין את סדר הזמנים:
  1. משיכת הנתונים הגולמיים (yfinance/SEC/RSS/Finviz) קורית תמיד סינכרונית, כאן ועכשיו,
     ברגע שהסקריפט רץ. זה קובע את "טריות" הנתונים - לא ה-Batch API.
  2. רק אחרי שיש נתונים "קפואים", הם נשלחים ל-Batch. Anthropic מעבדת את רוב ה-batches
     תוך פחות משעה, עם תקרה מובטחת של עד 24 שעות.
  3. יש כאן שני שלבי Batch ברצף (לא אחד), כי סוכן הסינתזה (שלב 3) תלוי בפלט של
     סוכני החילוץ (שלב 2) - אי אפשר לשלוח את שניהם באותו batch.

מתאים כשמריצים ניתוח על כמה מועמדות בבת אחת (למשל תוצאות גילוי הזדמנויות) ורוצים
לחסוך בעלות. לבדיקה אד-הוק מיידית של טיקר בודד - השתמש ב-orchestrator.run_full_analysis הרגיל.
"""

import json
import time
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import anthropic
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request

import config
from db import database
from data_sources import yahoo
from calc import portfolio as portfolio_calc
from agents.orchestrator import _gather_raw_data, _call_claude, _ensure_simple_explanation
from agents.prompts import (
    FUNDAMENTAL_SENTIMENT_SYSTEM_PROMPT,
    TECHNICAL_LETF_SYSTEM_PROMPT,
    ORCHESTRATOR_DEBATE_SYSTEM_PROMPT,
)

_client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)

POLL_INTERVAL_SECONDS = 30


def _parse_json_output(text: str) -> dict:
    text = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return json.loads(text)


def _submit_batch(requests: list[Request]) -> str:
    batch = _client.messages.batches.create(requests=requests)
    print(f"  Batch נשלח: {batch.id} ({len(requests)} בקשות)")
    return batch.id


def _wait_for_batch(batch_id: str) -> None:
    """חוסם עד שה-batch מסתיים. מריץ בתוך cron בלילה, אז חסימה כאן לא מפריעה לאף אחד."""
    while True:
        batch = _client.messages.batches.retrieve(batch_id)
        if batch.processing_status == "ended":
            print(f"  Batch {batch_id} הסתיים.")
            return
        counts = batch.request_counts
        print(f"  ...ממתין ({batch.processing_status}) - בעיבוד: {counts.processing}, "
              f"הצליחו: {counts.succeeded}, נכשלו: {counts.errored}")
        time.sleep(POLL_INTERVAL_SECONDS)


def _collect_batch_results(batch_id: str) -> dict[str, dict]:
    """מחזיר dict של custom_id -> JSON מפוענח (או None אם נכשל)."""
    results = {}
    for item in _client.messages.batches.results(batch_id):
        if item.result.type == "succeeded":
            text = item.result.message.content[0].text
            try:
                results[item.custom_id] = _parse_json_output(text)
            except json.JSONDecodeError:
                print(f"  אזהרה: {item.custom_id} החזיר JSON לא תקין, מדולג.")
                results[item.custom_id] = None
        else:
            print(f"  אזהרה: {item.custom_id} נכשל ({item.result.type}), מדולג.")
            results[item.custom_id] = None
    return results


def _retry_failed_synchronously(results: dict[str, dict], build_call: dict[str, tuple]) -> None:
    """
    עבור כל custom_id שנכשל ב-batch (result is None) - מנסה שוב פעם אחת בקריאה סינכרונית רגילה.
    זול יותר מלפתוח batch שני קטן, ומספיק אמין לכמות הכשלים הנמוכה שצפויה (בד"כ 0-2 טיקרים).
    build_call: dict של custom_id -> (system_prompt, user_content, model, max_tokens)
    משנה את results במקום (in-place).
    """
    failed_ids = [cid for cid, val in results.items() if val is None and cid in build_call]
    if not failed_ids:
        return
    print(f"  מנסה שוב סינכרונית עבור {len(failed_ids)} בקשות שנכשלו ב-batch: {failed_ids}")
    for cid in failed_ids:
        system_prompt, user_content, model, max_tokens = build_call[cid]
        try:
            results[cid] = _call_claude(system_prompt, user_content, model, max_tokens)
            print(f"    {cid}: הצליח בניסיון החוזר.")
        except Exception as e:
            print(f"    {cid}: נכשל גם בניסיון החוזר ({e}) - מדולג סופית.")
            results[cid] = None


def run_batch_analysis(tickers: list[str], portfolio_id: int = None, source: str = "manual") -> dict[str, dict]:
    """
    מריץ ניתוח מלא על רשימת טיקרים במצב Batch (50% הנחה, תשובות תוך דקות-שעה בד"כ).
    מחזיר dict: ticker -> full_report (באותו מבנה כמו run_full_analysis הרגיל).
    """
    tickers = [t.upper() for t in tickers]

    time_horizon = "medium"
    if portfolio_id is not None:
        portfolio = database.get_portfolio(portfolio_id)
        if portfolio:
            time_horizon = portfolio.get("time_horizon", "medium")

    # --- שלב 1: איסוף נתונים גולמיים לכולם (סינכרוני, מהיר, לא LLM) ---
    print(f"אוסף נתונים גולמיים עבור {len(tickers)} טיקרים (אופק: {time_horizon})...")
    raw_data = {}
    for ticker in tickers:
        try:
            raw_data[ticker] = _gather_raw_data(ticker, time_horizon=time_horizon)
        except Exception as e:
            print(f"  שגיאה באיסוף נתונים עבור {ticker}: {e} - מדולג.")

    valid_tickers = list(raw_data.keys())
    if not valid_tickers:
        print("לא נאספו נתונים לאף טיקר.")
        return {}

    # --- שלב 2: Batch ראשון - סוכני החילוץ (פונדמנטלי+סנטימנט, טכני+LETF) לכולם יחד ---
    print(f"\nשולח Batch שלב 1 (חילוץ) עבור {len(valid_tickers)} טיקרים...")
    stage1_requests = []
    stage1_call_params = {}  # custom_id -> (system, content, model, max_tokens), לשימוש ב-retry
    for ticker in valid_tickers:
        raw = raw_data[ticker]
        fund_input = json.dumps({
            "ticker": ticker,
            "time_horizon": time_horizon,
            "fundamental_metrics": raw["fundamental_metrics"],
            "finviz_snapshot": raw["finviz_snapshot"],
            "news": raw["news"],
        }, ensure_ascii=False)
        fund_cid = f"{ticker}:fundamental"
        stage1_call_params[fund_cid] = (FUNDAMENTAL_SENTIMENT_SYSTEM_PROMPT, fund_input, config.MODEL_EXTRACTION, 2000)
        stage1_requests.append(Request(
            custom_id=fund_cid,
            params=MessageCreateParamsNonStreaming(
                model=config.MODEL_EXTRACTION, max_tokens=2000,
                system=FUNDAMENTAL_SENTIMENT_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": fund_input}],
            ),
        ))
        tech_input = json.dumps({
            "ticker": ticker,
            "time_horizon": time_horizon,
            "technical_snapshot": raw["technical_snapshot"],
            "long_term_stats": raw["long_term_stats"],
            "leveraged_analysis": raw["letf_info"],
        }, ensure_ascii=False)
        tech_cid = f"{ticker}:technical"
        stage1_call_params[tech_cid] = (TECHNICAL_LETF_SYSTEM_PROMPT, tech_input, config.MODEL_EXTRACTION, 1000)
        stage1_requests.append(Request(
            custom_id=tech_cid,
            params=MessageCreateParamsNonStreaming(
                model=config.MODEL_EXTRACTION, max_tokens=1000,
                system=TECHNICAL_LETF_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": tech_input}],
            ),
        ))

    stage1_batch_id = _submit_batch(stage1_requests)
    _wait_for_batch(stage1_batch_id)
    stage1_results = _collect_batch_results(stage1_batch_id)
    _retry_failed_synchronously(stage1_results, stage1_call_params)

    # --- שלב 3: Batch שני - האורקסטרטור/דיבייט, תלוי בתוצאות שלב 1 ---
    print(f"\nשולח Batch שלב 2 (סינתזה/דיבייט)...")
    stage2_requests = []
    stage2_call_params = {}
    for ticker in valid_tickers:
        fund_result = stage1_results.get(f"{ticker}:fundamental")
        tech_result = stage1_results.get(f"{ticker}:technical")
        if fund_result is None or tech_result is None:
            print(f"  {ticker}: מדלג על שלב הסינתזה - שלב 1 נכשל.")
            continue
        orch_input = json.dumps({
            "fundamental_and_sentiment": fund_result,
            "technical_and_letf": tech_result,
        }, ensure_ascii=False)
        orch_cid = f"{ticker}:orchestrator"
        stage2_call_params[orch_cid] = (ORCHESTRATOR_DEBATE_SYSTEM_PROMPT, orch_input, config.MODEL_SYNTHESIS, 3000)
        stage2_requests.append(Request(
            custom_id=orch_cid,
            params=MessageCreateParamsNonStreaming(
                model=config.MODEL_SYNTHESIS, max_tokens=3000,
                system=ORCHESTRATOR_DEBATE_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": orch_input}],
            ),
        ))

    if not stage2_requests:
        print("אין בקשות תקינות לשלב הסינתזה.")
        return {}

    stage2_batch_id = _submit_batch(stage2_requests)
    _wait_for_batch(stage2_batch_id)
    stage2_results = _collect_batch_results(stage2_batch_id)
    _retry_failed_synchronously(stage2_results, stage2_call_params)

    # --- הרכבת הדוחות הסופיים ושמירה ---
    final_reports = {}
    for ticker in valid_tickers:
        final_result = stage2_results.get(f"{ticker}:orchestrator")
        if final_result is None:
            continue
        final_result = _ensure_simple_explanation(final_result)
        ticker_sector = raw_data[ticker].get("sector")
        portfolio_risk = portfolio_calc.build_portfolio_risk_context(
            ticker=ticker,
            ticker_sector=ticker_sector,
            confidence_score=final_result.get("overall_confidence_score", 0),
            portfolio_id=portfolio_id,
        )
        full_report = {
            "ticker": ticker,
            "raw_data": raw_data[ticker],
            "fundamental_and_sentiment": stage1_results.get(f"{ticker}:fundamental"),
            "technical_and_letf": stage1_results.get(f"{ticker}:technical"),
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
        final_reports[ticker] = full_report

    return final_reports
