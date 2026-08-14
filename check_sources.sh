#!/usr/bin/env bash
# בדיקת זמינות של כל מקורות הנתונים החיצוניים - הרץ את זה אצלך (יש לך גישת רשת, לי אין כאן).
# שימוש: bash check_sources.sh

echo "בודק זמינות מקורות נתונים..."
echo ""

check() {
    name="$1"
    url="$2"
    code=$(curl -s -o /dev/null -w "%{http_code}" -m 10 -A "Mozilla/5.0" "$url")
    if [[ "$code" == "200" || "$code" == "301" || "$code" == "302" ]]; then
        echo "✅ $name - זמין (HTTP $code)"
    else
        echo "❌ $name - בעיה (HTTP $code) - $url"
    fi
}

check "Yahoo Finance (API פנימי)"       "https://query1.finance.yahoo.com/v8/finance/chart/AAPL"
check "SEC EDGAR - מיפוי טיקרים"        "https://www.sec.gov/files/company_tickers.json"
check "SEC EDGAR - company facts"       "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
check "Reuters (דרך Google News RSS)"   "https://news.google.com/rss/search?q=when:24h+allinurl:reuters.com+business&hl=en-US&gl=US&ceid=US:en"
check "Bloomberg Markets RSS"           "https://feeds.bloomberg.com/markets/news.rss"
check "Yahoo Finance RSS (טיקר AAPL)"   "https://feeds.finance.yahoo.com/rss/2.0/headline?s=AAPL&region=US&lang=en-US"
check "Seeking Alpha RSS (טיקר AAPL)"   "https://seekingalpha.com/symbol/AAPL.rss"
check "Finviz (עמוד ציבורי)"            "https://finviz.com/quote.ashx?t=AAPL"

echo ""
echo "בודק גם כמה טיקרים ישראליים (בסיומת .TA) - אלה לא אומתו על ידי, בדוק כאן שהם באמת חוזרים:"
check "לאומי (LUMI.TA)"                  "https://query1.finance.yahoo.com/v8/finance/chart/LUMI.TA"
check "פועלים (POLI.TA)"                 "https://query1.finance.yahoo.com/v8/finance/chart/POLI.TA"
check "כי\"ל (ICL.TA)"                   "https://query1.finance.yahoo.com/v8/finance/chart/ICL.TA"
check "בזק (BEZQ.TA)"                    "https://query1.finance.yahoo.com/v8/finance/chart/BEZQ.TA"
echo "אם מישהו מהטיקרים הישראליים מסומן ❌, עדכן את config.SECTOR_UNIVERSE_TA עם הסימול הנכון."

echo ""
echo "אם משהו מסומן ❌ - הכתובת השתנתה או נחסמה. עדכן את config.py (RSS_FEEDS) בהתאם,"
echo "או שאל אותי ואני אעזור למצוא כתובת מעודכנת."
