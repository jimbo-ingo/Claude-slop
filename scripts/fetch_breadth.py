"""Market breadth for the Daily Brief: ASX movers, 52-week highs and lows,
ASX sectors and theme ETFs.

Writes data/breadth.json. Runs after fetch_markets.py in the same Action.
ASX 200 members come from Wikipedia's S&P/ASX 200 table; the last good list
is kept in data/asx200.json so a failed lookup does not stop the job.
Sector moves are equal-weighted averages of the members' moves.
"""

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
import yfinance as yf
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
LIST_PATH = ROOT / "data" / "asx200.json"
OUT_PATH = ROOT / "data" / "breadth.json"
UA = {"User-Agent": "Mozilla/5.0 (compatible; DailyBriefBot/1.0; +https://github.com/jimbo-ingo/Claude-slop)"}

# name, ticker. US-listed ETFs, chosen as liquid proxies for themes the brief tracks.
THEMES = [
    ("Semiconductors", "SMH"),
    ("Software", "IGV"),
    ("Robotics and AI", "BOTZ"),
    ("Quantum computing", "QTUM"),
    ("Space", "UFO"),
    ("US aerospace and defence", "ITA"),
    ("Uranium", "URA"),
    ("Lithium and batteries", "LIT"),
    ("Rare earths and strategic metals", "REMX"),
    ("Copper miners", "COPX"),
    ("Gold miners", "GDX"),
    ("Grid infrastructure", "GRID"),
    ("Clean energy", "ICLN"),
    ("Biotech", "XBI"),
    ("Water", "PHO"),
    ("China internet", "KWEB"),
]


def asx200_members(errors):
    """[{code, name, sector}] from Wikipedia, falling back to the cached list."""
    try:
        r = requests.get("https://en.wikipedia.org/wiki/S%26P/ASX_200", headers=UA, timeout=30)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        best = []
        for table in soup.select("table.wikitable"):
            heads = [th.get_text(" ", strip=True).lower() for th in table.select("tr th")]
            if not any("code" in h or "ticker" in h for h in heads):
                continue
            rows = []
            first = table.select_one("tr")
            cols = [c.get_text(" ", strip=True).lower() for c in first.find_all(["th", "td"])]
            ci = next((i for i, c in enumerate(cols) if "code" in c or "ticker" in c), None)
            ni = next((i for i, c in enumerate(cols) if "company" in c or "name" in c), None)
            si = next((i for i, c in enumerate(cols) if "sector" in c), None)
            if ci is None:
                continue
            for tr in table.select("tr")[1:]:
                cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
                if len(cells) <= ci:
                    continue
                code = cells[ci].upper().replace("ASX:", "").strip()
                if not code.isalnum() or not 2 <= len(code) <= 4:
                    continue
                rows.append({
                    "code": code,
                    "name": cells[ni] if ni is not None and ni < len(cells) else code,
                    "sector": cells[si] if si is not None and si < len(cells) else "",
                })
            if len(rows) > len(best):
                best = rows
        if len(best) >= 150:
            LIST_PATH.write_text(json.dumps(best, indent=1))
            return best
        errors.append(f"ASX 200 list: only {len(best)} rows found on Wikipedia; using cached list")
    except Exception as e:  # noqa: BLE001
        errors.append(f"ASX 200 list: {e}; using cached list")
    if LIST_PATH.exists():
        return json.loads(LIST_PATH.read_text())
    return []


def closes(df, ticker):
    """Daily closes for one ticker from a multi-ticker download, as [(date, close)]."""
    try:
        s = df[ticker]["Close"] if ticker in df.columns.get_level_values(0) else df["Close"]
    except Exception:  # noqa: BLE001
        return []
    out = []
    for ts, v in s.items():
        if v is None or (isinstance(v, float) and math.isnan(v)):
            continue
        out.append((ts.strftime("%Y-%m-%d"), float(v)))
    return out


def move(c, n):
    if len(c) <= n:
        return None
    a, b = c[-1 - n][1], c[-1][1]
    return round((b / a - 1) * 100, 2) if a else None


def main():
    errors = []
    members = asx200_members(errors)
    out = {"fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "source": "Yahoo Finance via yfinance; ASX 200 members from Wikipedia",
           "errors": errors}

    stocks = []
    if members:
        tickers = [m["code"] + ".AX" for m in members]
        df = yf.download(tickers, period="1y", interval="1d", group_by="ticker",
                         auto_adjust=False, threads=True, progress=False)
        series = {m["code"]: closes(df, m["code"] + ".AX") for m in members}
        latest = max((c[-1][0] for c in series.values() if c), default=None)
        for m in members:
            c = series[m["code"]]
            if len(c) < 30 or c[-1][0] != latest:
                continue
            prior = [v for _, v in c[-253:-1]]
            last = c[-1][1]
            stocks.append({
                "code": m["code"], "name": m["name"], "sector": m["sector"],
                "level": round(last, 3), "chg": move(c, 1), "m1": move(c, 21), "m3": move(c, 63),
                "high52": bool(prior) and last >= max(prior),
                "low52": bool(prior) and last <= min(prior),
            })
        out["asx_date"] = latest
        out["asx_count"] = len(stocks)
        if len(stocks) < 100:
            errors.append(f"Only {len(stocks)} ASX 200 stocks had data for {latest}")

    ranked = [s for s in stocks if s["chg"] is not None]
    ranked.sort(key=lambda s: s["chg"], reverse=True)
    pick = lambda s: {k: s[k] for k in ("code", "name", "sector", "level", "chg")}
    out["asx_top"] = [pick(s) for s in ranked[:6]]
    out["asx_bottom"] = [pick(s) for s in ranked[::-1][:6]]
    out["highs"] = [pick(s) for s in ranked if s["high52"]][:12]
    out["lows"] = [pick(s) for s in ranked[::-1] if s["low52"]][:12]
    out["advancers"] = sum(1 for s in ranked if s["chg"] > 0)
    out["decliners"] = sum(1 for s in ranked if s["chg"] < 0)

    sectors = {}
    for s in stocks:
        if s["sector"]:
            sectors.setdefault(s["sector"], []).append(s)
    avg = lambda xs: round(sum(xs) / len(xs), 2) if xs else None
    out["sectors"] = sorted(
        ({"name": k, "count": len(v),
          "chg": avg([x["chg"] for x in v if x["chg"] is not None]),
          "m1": avg([x["m1"] for x in v if x["m1"] is not None]),
          "m3": avg([x["m3"] for x in v if x["m3"] is not None])} for k, v in sectors.items()),
        key=lambda x: x["chg"] if x["chg"] is not None else -999, reverse=True)

    themes = []
    try:
        tdf = yf.download([t for _, t in THEMES], period="6mo", interval="1d", group_by="ticker",
                          auto_adjust=False, threads=True, progress=False)
        for name, t in THEMES:
            c = closes(tdf, t)
            if len(c) < 2:
                errors.append(f"{t}: no data")
                continue
            themes.append({"name": name, "ticker": t, "level": round(c[-1][1], 2), "date": c[-1][0],
                           "chg": move(c, 1), "m1": move(c, 21), "m3": move(c, 63)})
    except Exception as e:  # noqa: BLE001
        errors.append(f"Theme ETFs: {e}")
    out["themes"] = themes

    OUT_PATH.write_text(json.dumps(out, indent=1))
    print(f"ASX stocks {len(stocks)} for {out.get('asx_date')}, sectors {len(out['sectors'])}, "
          f"themes {len(themes)}, errors {len(errors)}")
    for e in errors:
        print("  -", e)
    if not stocks and not themes:
        sys.exit(1)


if __name__ == "__main__":
    main()
