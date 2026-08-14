"""
שכבת גישה למסד הנתונים המקומי (SQLite) - ארכיטקטורת ריבוי תיקים (portfolios).
"""

import sqlite3
import json
import hashlib
from datetime import datetime, timedelta
from contextlib import contextmanager

import config


@contextmanager
def get_conn():
    conn = sqlite3.connect(config.DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    schema_path = __file__.replace("database.py", "schema.sql")
    with open(schema_path, "r", encoding="utf-8") as f:
        schema = f.read()
    with get_conn() as conn:
        conn.executescript(schema)


# ---------------------------------------------------------------------------
# קאשינג כללי
# ---------------------------------------------------------------------------

def cache_get(key: str, ttl_hours: float):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT data_json, fetched_at FROM cache WHERE cache_key = ?", (key,)
        ).fetchone()
    if not row:
        return None
    fetched_at = datetime.fromisoformat(row["fetched_at"])
    if datetime.utcnow() - fetched_at > timedelta(hours=ttl_hours):
        return None
    return json.loads(row["data_json"])


def cache_set(key: str, data) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO cache (cache_key, data_json, fetched_at) VALUES (?, ?, ?)",
            (key, json.dumps(data, ensure_ascii=False), datetime.utcnow().isoformat()),
        )


# ---------------------------------------------------------------------------
# חדשות שכבר עובדו
# ---------------------------------------------------------------------------

def news_hash(headline: str, source: str) -> str:
    return hashlib.sha256(f"{source}:{headline}".encode("utf-8")).hexdigest()


def is_news_seen(headline: str, source: str) -> bool:
    h = news_hash(headline, source)
    with get_conn() as conn:
        row = conn.execute("SELECT 1 FROM seen_news WHERE news_hash = ?", (h,)).fetchone()
    return row is not None


def mark_news_seen(headline: str, source: str, ticker: str = None) -> None:
    h = news_hash(headline, source)
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO seen_news (news_hash, ticker, headline, source, seen_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (h, ticker, headline, source, datetime.utcnow().isoformat()),
        )


# ---------------------------------------------------------------------------
# תיקים (Portfolios)
# ---------------------------------------------------------------------------

def create_portfolio(name: str, market: str, currency: str, total_capital: float,
                      risk_score: int = None, risk_answers: dict = None, time_horizon: str = "medium") -> int:
    """market: 'US' או 'TA'. time_horizon: 'short'/'medium'/'long'. מחזיר את ה-id של התיק החדש."""
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO portfolios (name, market, currency, total_capital, risk_score, "
            "risk_answers_json, time_horizon, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (name, market, currency, total_capital, risk_score,
             json.dumps(risk_answers, ensure_ascii=False) if risk_answers else None,
             time_horizon, datetime.utcnow().isoformat()),
        )
        return cur.lastrowid


def get_portfolio(portfolio_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM portfolios WHERE id = ?", (portfolio_id,)).fetchone()
    return dict(row) if row else None


def get_all_portfolios() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM portfolios ORDER BY created_at").fetchall()
    return [dict(r) for r in rows]


def update_portfolio_risk_profile(portfolio_id: int, risk_score: int, risk_answers: dict) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE portfolios SET risk_score = ?, risk_answers_json = ? WHERE id = ?",
            (risk_score, json.dumps(risk_answers, ensure_ascii=False), portfolio_id),
        )


def update_portfolio_capital(portfolio_id: int, total_capital: float) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE portfolios SET total_capital = ? WHERE id = ?", (total_capital, portfolio_id))


def update_portfolio_time_horizon(portfolio_id: int, time_horizon: str) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE portfolios SET time_horizon = ? WHERE id = ?", (time_horizon, portfolio_id))


def delete_portfolio(portfolio_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM portfolios WHERE id = ?", (portfolio_id,))


# ---------------------------------------------------------------------------
# אחזקות - משויכות לתיק ספציפי
# ---------------------------------------------------------------------------

def upsert_holding(portfolio_id: int, ticker: str, shares: float, avg_cost: float, sector: str = None):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO holdings (portfolio_id, ticker, shares, avg_cost, sector, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(portfolio_id, ticker) DO UPDATE SET shares=excluded.shares, "
            "avg_cost=excluded.avg_cost, sector=COALESCE(excluded.sector, holdings.sector), "
            "updated_at=excluded.updated_at",
            (portfolio_id, ticker.upper(), shares, avg_cost, sector, datetime.utcnow().isoformat()),
        )


def remove_holding(portfolio_id: int, ticker: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM holdings WHERE portfolio_id = ? AND ticker = ?",
                     (portfolio_id, ticker.upper()))


def get_holdings(portfolio_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM holdings WHERE portfolio_id = ?", (portfolio_id,)).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# היסטוריית ניתוחים - portfolio_id אופציונלי (None = לא שויך לתיק)
# ---------------------------------------------------------------------------

def save_analysis(ticker: str, final_recommendation: str, confidence_score: float, full_report: dict,
                   source: str = "manual", portfolio_id: int = None):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO analysis_history (ticker, portfolio_id, run_at, final_recommendation, "
            "confidence_score, source, full_report_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ticker, portfolio_id, datetime.utcnow().isoformat(), final_recommendation,
             confidence_score, source, json.dumps(full_report, ensure_ascii=False)),
        )


def get_analysis_history(ticker: str, limit: int = 10):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM analysis_history WHERE ticker = ? ORDER BY run_at DESC LIMIT ?",
            (ticker, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def get_analyses_older_than(min_age_days: int, portfolio_id: int = None) -> list[dict]:
    """כל הניתוחים שעברו לפחות min_age_days ימים. אם portfolio_id ניתן, רק ניתוחים ששויכו לתיק הזה."""
    cutoff = (datetime.utcnow() - timedelta(days=min_age_days)).isoformat()
    with get_conn() as conn:
        if portfolio_id is not None:
            rows = conn.execute(
                "SELECT * FROM analysis_history WHERE run_at <= ? AND portfolio_id = ? ORDER BY run_at DESC",
                (cutoff, portfolio_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM analysis_history WHERE run_at <= ? AND portfolio_id IS NOT NULL "
                "ORDER BY run_at DESC",
                (cutoff,),
            ).fetchall()
    return [dict(r) for r in rows]
