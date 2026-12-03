"""Fetch daily market data from Yahoo Finance for the Daily Brief.

Writes data/markets.json: for each market, the latest level, the change on
the previous close, whether the latest bar is a finished close or still
trading, and about 3 months of daily closes for the trend line.
"""

import json
import time
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import csv
import io

import requests
import yfinance as yf

# key, name, group, Yahoo ticker, change type, decimals, exchange tz, open, close (local hours)
# Markets with tz=None trade around the clock (FX, futures, crypto) and are marked "live".
MARKETS = [
    ("ASX200", "ASX 200", "Australia", "^AXJO", "pct", 1, "Australia/Sydney", 10.0, 16.2),
    ("AUDUSD", "AUD/USD", "Australia", "AUDUSD=X", "pct", 4, None, 0, 0),
    ("AU10Y", "Australian 10-year yield", "Australia", "RBA:FCMYGBAG10D", "bp", 2, "Australia/Sydney", 8.5, 16.5),
    ("SPX", "S&P 500", "US", "^GSPC", "pct", 2, "America/New_York", 9.5, 16.0),
    ("IXIC", "Nasdaq Composite", "US", "^IXIC", "pct", 2, "America/New_York", 9.5, 16.0),
    ("US10Y", "US 10-year yield", "US", "^TNX", "bp", 2, "America/New_York", 8.0, 15.0),
    ("DXY", "US dollar index", "US", "DX-Y.NYB", "pct", 2, None, 0, 0),
    ("VIX", "VIX", "US", "^VIX", "pct", 2, "America/New_York", 9.5, 16.25),
    ("N225", "Nikkei 225", "Asia", "^N225", "pct", 0, "Asia/Tokyo", 9.0, 15.5),
    ("HSI", "Hang Seng", "Asia", "^HSI", "pct", 0, "Asia/Hong_Kong", 9.5, 16.2),
    ("CSI300", "CSI 300", "Asia", "000300.SS", "pct", 2, "Asia/Shanghai", 9.5, 15.0),
    ("USDCNY", "USD/CNY", "Asia", "CNY=X|USDCNY=X|CNH=X", "pct", 4, None, 0, 0),
    ("STOXX600", "Stoxx 600", "Europe", "^STOXX", "pct", 2, "Europe/Berlin", 9.0, 17.5),
    ("FTSE", "FTSE 100", "Europe", "^FTSE", "pct", 1, "Europe/London", 8.0, 16.5),
    ("EURUSD", "EUR/USD", "Europe", "EURUSD=X", "pct", 4, None, 0, 0),
    ("GOLD", "Gold (US$/oz)", "Commodities", "GC=F", "pct", 0, None, 0, 0),
    ("BRENT", "Brent crude (US$/bbl)", "Commodities", "BZ=F", "pct", 2, None, 0, 0),
    ("COPPER", "Copper (US$/lb)", "Commodities", "HG=F", "pct", 2, None, 0, 0),
    ("IRONORE", "Iron ore 62% (US$/t)", "Commodities", "TIO=F", "pct", 2, None, 0, 0),
    ("BTC", "Bitcoin (US$)", "Crypto", "BTC-USD", "pct", 0, None, 0, 0),
]

HISTORY_POINTS = 66  # about 3 months of trading days


def clean(series):
    """Drop missing values and return [(date, close)] in date order."""
    out = []
    for ts, value in series.items():
        if value is None or (isinstance(value, float) and math.isnan(value)):
            continue
        out.append((ts.date().isoformat(), float(value)))
    return out


def fetch(tickers, errors):
    """Daily closes for the first ticker (of 'A|B|C' alternatives) that returns data.

    Each ticker is fetched on its own so that markets in different time zones
    keep their own trading dates. Yahoo's daily history for non-US indices often
    lags by a day, so the last five days are rebuilt from hourly bars and merged in.
    Returns (ticker used, [(date, close)]).
    """
    for ticker in tickers.split("|"):
        for attempt in range(2):
            try:
                t = yf.Ticker(ticker)
                daily = t.history(period="6mo", interval="1d", auto_adjust=False)
                merged = dict(clean(daily["Close"])) if not daily.empty else {}
                hourly = t.history(period="5d", interval="60m", auto_adjust=False)
                if not hourly.empty:
                    # Last hourly close of each local date; only fills days the daily feed is missing,
                    # so official daily closes always win.
                    for d, v in dict(clean(hourly["Close"])).items():
                        merged.setdefault(d, v)
                if merged:
                    return ticker, sorted(merged.items())
                break
            except Exception as exc:
                errors.append(f"{ticker}: {exc}")
                time.sleep(3)
        time.sleep(0.5)
    errors.append(f"{tickers}: no data")
    return tickers.split("|")[0], []


RBA_TABLES = ["https://www.rba.gov.au/statistics/tables/csv/f2-data.csv",
              "https://www.rba.gov.au/statistics/tables/csv/f2.1-data.csv"]


def fetch_rba(series_id, errors):
    """Daily Australian Government bond yields from the RBA's statistical table F2 (CSV)."""
    for url in RBA_TABLES:
        try:
            r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0 DailyBrief"})
            r.raise_for_status()
            rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig", errors="replace"))))
            ids = next(row for row in rows if row and row[0].strip() == "Series ID")
            col = [c.strip() for c in ids].index(series_id)
            points = []
            for row in rows:
                if len(row) <= col or not row[col].strip():
                    continue
                try:
                    d = datetime.strptime(row[0].strip(), "%d-%b-%Y").date().isoformat()
                    points.append((d, float(row[col])))
                except ValueError:
                    continue
            if points:
                return sorted(points)
            errors.append(f"{url}: no data for {series_id}")
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {str(exc)[:100]}")
    return []


def fetch_cnbc(symbol, errors):
    """Latest quote from CNBC's public quote service: (date, last, previous close, intraday?)."""
    url = ("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
           f"?symbols={symbol}&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json")
    try:
        r = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0 DailyBrief"})
        r.raise_for_status()
        q = r.json()["FormattedQuoteResult"]["FormattedQuote"][0]
        num = lambda v: float(str(v).replace("%", "").replace(",", "")) if v not in (None, "", "UNCH") else None
        last, prev = num(q.get("last")), num(q.get("previous_day_closing"))
        when = datetime.fromisoformat(q["last_time"].replace("+1000", "+10:00").replace("+1100", "+11:00"))
        return when.date().isoformat(), last, prev, q.get("curmktstatus", "")
    except Exception as exc:
        errors.append(f"CNBC {symbol}: {type(exc).__name__}: {str(exc)[:100]}")
        return None


def status_for(last_date, tz, open_h, close_h, now_utc):
    """'close' if the latest bar is finished, 'intraday' if the market is still trading."""
    if tz is None:
        return "live"
    local = now_utc.astimezone(ZoneInfo(tz))
    hour = local.hour + local.minute / 60
    if last_date == local.date().isoformat() and local.weekday() < 5 and open_h <= hour < close_h:
        return "intraday"
    return "close"


def main():
    now = datetime.now(timezone.utc)
    path = Path(__file__).resolve().parent.parent / "data" / "markets.json"
    previous = {}
    if path.exists():
        try:
            previous = {m["key"]: m.get("history", []) for m in json.loads(path.read_text())["markets"]}
        except Exception:
            previous = {}

    markets, errors, live = [], [], None
    for key, name, group, ticker, chg_type, dec, tz, open_h, close_h in MARKETS:
        row = {"key": key, "name": name, "group": group, "ticker": ticker, "dec": dec,
               "chg_type": chg_type, "level": None, "prev": None, "chg": None,
               "last_date": None, "status": "no data", "history": []}
        if ticker:
            if ticker.startswith("RBA:"):
                # Same-day level from CNBC; history from the RBA's table F2 (published with a lag of
                # up to a week), plus the levels this job has saved on earlier days.
                points = fetch_rba(ticker[4:], errors)
                live = fetch_cnbc("AU10Y", errors)
                if live and live[1] is not None:
                    merged = dict(previous.get(key, []))
                    merged.update(points)
                    merged[live[0]] = live[1]
                    points = sorted(merged.items())
            else:
                ticker, points = fetch(ticker, errors)
            row["ticker"] = "CNBC AU10Y + RBA table F2" if key == "AU10Y" else ticker
            # Keep earlier history from the last run so gaps in Yahoo's feed fill over time.
            merged = dict((d, v) for d, v in previous.get(key, []))
            merged.update(points)
            points = sorted(merged.items())
            if key == "US10Y" and points and points[-1][1] > 20:
                points = [(d, v / 10) for d, v in points]  # older ^TNX quotes are yield x 10
            if points:
                level = points[-1][1]
                prev = points[-2][1] if len(points) > 1 else None
                if key == "AU10Y" and live and live[2] is not None:
                    prev = live[2]
                if prev:
                    chg = (level - prev) * 100 if chg_type == "bp" else (level / prev - 1) * 100
                else:
                    chg = None
                row.update(level=round(level, 4), prev=round(prev, 4) if prev else None,
                           chg=round(chg, 2) if chg is not None else None,
                           last_date=points[-1][0],
                           status=status_for(points[-1][0], tz, open_h, close_h, now),
                           history=[[d, round(v, 4)] for d, v in points[-HISTORY_POINTS:]])
        if chg_type == "bp":
            row["unit"] = "%"
        markets.append(row)

    out = {"fetched_at_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
           "source": "Yahoo Finance via yfinance",
           "errors": errors, "markets": markets}
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    ok = sum(1 for m in markets if m["level"] is not None)
    print(f"Wrote {path} with {ok}/{len(markets)} markets; errors: {errors}")
    if ok == 0:
        sys.exit("Yahoo returned no data")


if __name__ == "__main__":
    main()
