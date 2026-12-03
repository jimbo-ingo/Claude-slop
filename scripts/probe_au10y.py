"""One-off probe: which sources give a same-day Australian 10-year yield?"""
import json, re, traceback
import requests, yfinance as yf
out = {}
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}
for sym in ["AU10Y.BD", "^AU10Y", "AU10YT=RR", "AUS10Y", "YAU10Y", "XT=F", "YM=F", "^IRX"]:
    try:
        h = yf.Ticker(sym).history(period="5d")
        out["yahoo:" + sym] = [[str(i.date()), float(v)] for i, v in h["Close"].items()][-3:] if not h.empty else "empty"
    except Exception as e:
        out["yahoo:" + sym] = f"{type(e).__name__}: {str(e)[:120]}"
tests = {
 "cnbc": "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=AU10Y-AU&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json",
 "cnbc2": "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=AU10Y&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json",
 "wgb": "https://www.worldgovernmentbonds.com/bond-historical-data/australia/10-years/",
 "te": "https://tradingeconomics.com/australia/government-bond-yield",
 "mw": "https://www.marketwatch.com/investing/bond/tmbmkau-10y?countrycode=bx",
 "investing": "https://www.investing.com/rates-bonds/australia-10-year-bond-yield",
 "asx_xt": "https://www.asx.com.au/markets/trade-our-derivatives-market/futures-market/asx-24-interest-rate-futures",
 "rba_f2_daily": "https://www.rba.gov.au/statistics/tables/csv/f2-data.csv",
 "aofm": "https://www.aofm.gov.au/securities/treasury-bonds",
 "stooq": "https://stooq.com/q/d/l/?s=10aty.b&i=d",
}
for k, u in tests.items():
    try:
        r = requests.get(u, headers=UA, timeout=25)
        body = r.text
        hit = re.findall(r'"last"\s*:\s*"?([\d.]+)|(\d\.\d{2,4})\s*%', body)[:5]
        out[k] = {"status": r.status_code, "len": len(body), "hits": hit, "head": body[:300] if k in ("cnbc", "cnbc2", "stooq") else ""}
    except Exception as e:
        out[k] = f"{type(e).__name__}: {str(e)[:120]}"
open("data/probe.json", "w").write(json.dumps(out, indent=1))
print(json.dumps(out, indent=1)[:3000])
