-- סכימת מסד הנתונים - ארכיטקטורת ריבוי תיקים (portfolios)

CREATE TABLE IF NOT EXISTS cache (
    cache_key TEXT PRIMARY KEY,      -- לדוגמה: "fundamentals:AAPL"
    data_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL         -- ISO timestamp
);

-- כל תיק הוא ישות נפרדת לגמרי: שוק בלעדי, הון, מטבע, ופרופיל סיכון משלו.
CREATE TABLE IF NOT EXISTS portfolios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    market TEXT NOT NULL,             -- 'US' או 'TA' - בלעדי, לא מעורבב
    currency TEXT NOT NULL,           -- '$' או '₪'
    total_capital REAL NOT NULL,
    risk_score INTEGER,               -- 3-9, מחושב משאלון הסיכון
    risk_answers_json TEXT,           -- שמירת התשובות הגולמיות, לצורך עריכה עתידית
    time_horizon TEXT NOT NULL DEFAULT 'medium',  -- 'short' / 'medium' / 'long' - קובע מה נאסף ואיך מנתחים
    created_at TEXT NOT NULL
);

-- אחזקות משויכות לתיק ספציפי - אותו טיקר יכול להופיע בכמה תיקים שונים
CREATE TABLE IF NOT EXISTS holdings (
    portfolio_id INTEGER NOT NULL,
    ticker TEXT NOT NULL,
    shares REAL NOT NULL,
    avg_cost REAL NOT NULL,
    sector TEXT,                      -- ממולא אוטומטית מ-yfinance אם ריק
    updated_at TEXT NOT NULL,
    PRIMARY KEY (portfolio_id, ticker),
    FOREIGN KEY (portfolio_id) REFERENCES portfolios(id) ON DELETE CASCADE
);

-- היסטוריית ניתוחים - portfolio_id ריק (NULL) עבור בדיקות עצמאיות שלא שויכו לתיק
CREATE TABLE IF NOT EXISTS analysis_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL,
    portfolio_id INTEGER,             -- NULL אם לא שויך לתיק ספציפי
    run_at TEXT NOT NULL,
    final_recommendation TEXT,
    confidence_score REAL,
    source TEXT DEFAULT 'manual',     -- 'manual', 'discovery', 'chat'
    full_report_json TEXT NOT NULL,
    FOREIGN KEY (portfolio_id) REFERENCES portfolios(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS seen_news (
    news_hash TEXT PRIMARY KEY,
    ticker TEXT,
    headline TEXT,
    source TEXT,
    seen_at TEXT NOT NULL
);
