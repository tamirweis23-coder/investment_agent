"""
מקור חדשות: RSS feeds ציבוריים.
זו הדרך הלגיטימית לקבל כותרות מ-Reuters, Bloomberg ו-Seeking Alpha בלי scraping
של דפי ה-HTML (שחסום/מוגן בוט/מאחורי פייוול). מקבלים כותרת + תקציר קצר, לא כתבה מלאה.

הערה: כתובות RSS משתנות מדי פעם מצד המפרסמים. אם פיד מסוים מפסיק לעבוד,
בדוק כתובת מעודכנת ועדכן ב-config.py.
"""

import feedparser
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
import config


def _parse_feed(url: str, source_label: str, max_items: int = 15) -> list[dict]:
    feed = feedparser.parse(url)
    items = []
    for entry in feed.entries[:max_items]:
        items.append({
            "headline": entry.get("title", ""),
            "summary": entry.get("summary", "")[:500],  # תקציר קצר בלבד
            "source": source_label,
            "link": entry.get("link", ""),
            "published_at": entry.get("published", entry.get("updated", "")),
        })
    return items


def get_reuters_business_news(max_items: int = 15) -> list[dict]:
    return _parse_feed(config.RSS_FEEDS["reuters_business"], "Reuters", max_items)


def get_bloomberg_markets_news(max_items: int = 15) -> list[dict]:
    return _parse_feed(config.RSS_FEEDS["bloomberg_markets"], "Bloomberg", max_items)


def get_seeking_alpha_ticker_news(ticker: str, max_items: int = 15) -> list[dict]:
    url = config.RSS_FEEDS["seeking_alpha_ticker"].format(ticker=ticker)
    return _parse_feed(url, "Seeking Alpha", max_items)


def get_yahoo_ticker_rss(ticker: str, max_items: int = 15) -> list[dict]:
    """ערוץ נוסף/גיבוי לחדשות פר-טיקר, מקביל ל-get_yahoo_news אבל דרך RSS ישיר."""
    url = config.RSS_FEEDS["yahoo_finance_ticker"].format(ticker=ticker)
    return _parse_feed(url, "Yahoo Finance", max_items)


def get_all_news_for_ticker(ticker: str) -> list[dict]:
    """
    מאגד חדשות רלוונטיות לטיקר: כלליות (Reuters/Bloomberg - מסוננות לפי אזכור הטיקר/שם החברה)
    + ספציפיות (Seeking Alpha, Yahoo).
    הסינון של הפידים הכלליים לפי רלוונטיות נעשה בשלב הסוכן (LLM), לא כאן.
    """
    all_items = []
    all_items += get_seeking_alpha_ticker_news(ticker)
    all_items += get_yahoo_ticker_rss(ticker)
    # פידים כלליים - מובאים כרקע מאקרו, מסומנים בנפרד
    macro_items = get_reuters_business_news() + get_bloomberg_markets_news()
    for item in macro_items:
        item["is_macro_general"] = True
    all_items += macro_items
    return all_items
