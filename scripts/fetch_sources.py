"""Daily source sweep for the Daily Brief.

Reads config/sources.json and writes data/sources.json: for every source, what
it published recently (title, link, date, short summary), plus a status line so
a broken source is visible. Four kinds of source:
  feed     an RSS/Atom feed
  page     a web page: use its RSS link if it has one, otherwise list article
           links that weren't there on the previous run
  podcast  found on Apple Podcasts by name, then read from its RSS feed
  sec_cik  an SEC filer's recent filings (e.g. a 13F)
  gnews    a Google News search, for sites that block feeds
  special  "asx" (ASX company announcements) or "ctgov" (ClinicalTrials.gov phase 3 trials)
"""

import calendar
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlparse

import feedparser
try:
    from googlenewsdecoder import gnewsdecoder
except Exception:  # decoder is optional: without it, Google News links are kept
    gnewsdecoder = None
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "sources.json"
OUT = ROOT / "data" / "sources.json"
SEEN = ROOT / "data" / "seen_links.json"
WINDOW_HOURS = 48   # items newer than this are reported
MAX_ITEMS = 12      # per source
UA = {"User-Agent": "Mozilla/5.0 (compatible; DailyBriefSweep/1.0; +https://github.com/jimbo-ingo/Claude-slop)",
      "Accept-Language": "en-AU,en;q=0.8"}
SEC_UA = {"User-Agent": "DailyBrief sweep jimbo-ingo@users.noreply.github.com", "Accept-Encoding": "gzip, deflate"}
NOW = datetime.now(timezone.utc)


def text(html, limit=320):
    s = BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)
    s = re.sub(r"\s+", " ", unescape(s))
    return s[:limit] + ("…" if len(s) > limit else "")


def get(url, headers=UA, timeout=40):
    for wait in (0, 6):  # one retry: some hosts refuse a burst of requests, then allow the next
        time.sleep(wait)
        r = requests.get(url, headers=headers, timeout=timeout)
        if r.status_code not in (403, 429, 503):
            break
    r.raise_for_status()
    return r


def entry_time(e):
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        t = e.get(key)
        if t:
            return datetime.fromtimestamp(calendar.timegm(t), timezone.utc)
    return None


def from_feed(url, headers=UA):
    r = get(url, headers=headers)
    feed = feedparser.parse(r.content)
    if not feed.entries:
        raise ValueError("feed has no entries")
    items, cutoff = [], NOW - timedelta(hours=WINDOW_HOURS)
    for e in feed.entries:
        when = entry_time(e)
        if when and when < cutoff:
            continue
        items.append({"title": text(e.get("title", ""), 200), "url": e.get("link", ""),
                      "published": when.isoformat() if when else None,
                      "summary": text(e.get("summary", "") or e.get("description", ""))})
    return items[:MAX_ITEMS], f"feed ok ({len(feed.entries)} entries)"


def from_podcast(term, by=""):
    """Find a podcast on Apple Podcasts; if 'by' is given, the publisher or title must contain it."""
    r = requests.get("https://itunes.apple.com/search", params={"term": term, "entity": "podcast", "limit": 10},
                     headers=UA, timeout=20)
    r.raise_for_status()
    results = [x for x in r.json().get("results", []) if x.get("feedUrl")]
    if by:
        results = [x for x in results if by.lower() in (x.get("artistName", "") + " " + x.get("collectionName", "")).lower()]
    if not results:
        raise ValueError(f"podcast '{term}' by '{by}' not found on Apple Podcasts")
    items, note = from_feed(results[0]["feedUrl"])
    return items, f"{note}; matched '{results[0].get('collectionName')}' by {results[0].get('artistName')}"


def from_sec(cik):
    r = get(f"https://data.sec.gov/submissions/CIK{cik.zfill(10)}.json", headers=SEC_UA)
    recent = r.json().get("filings", {}).get("recent", {})
    items, cutoff = [], (NOW - timedelta(days=7)).date().isoformat()
    for form, date, acc, doc in zip(recent.get("form", []), recent.get("filingDate", []),
                                    recent.get("accessionNumber", []), recent.get("primaryDocument", [])):
        if date < cutoff:
            break
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{doc}"
        items.append({"title": f"{form} filed {date}", "url": url, "published": date, "summary": ""})
    return items[:MAX_ITEMS], "sec ok"


ARTICLE_HINT = re.compile(r"/(\d{4}/|news|insights?|research|articles?|ideas|media|speech|release|publications?|analysis|blog|posts?|reports?|commentary|economics|p/)", re.I)


def from_page(url, seen):
    r = get(url)
    soup = BeautifulSoup(r.text, "html.parser")
    alt = soup.find("link", attrs={"rel": "alternate", "type": re.compile("rss|atom", re.I)})
    if alt and alt.get("href"):
        feed_url = urljoin(url, alt["href"])
        try:
            items, note = from_feed(feed_url)
            return items, f"found feed {feed_url}; {note}"
        except Exception:
            pass  # fall back to listing links
    host = urlparse(url).netloc.replace("www.", "")
    links = {}
    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"]).split("#")[0]
        title = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        p = urlparse(href)
        if p.scheme != "https" or host not in p.netloc or href.rstrip("/") == url.rstrip("/"):
            continue
        if len(title) < 25 or len(title) > 220 or not ARTICLE_HINT.search(p.path):
            continue
        links.setdefault(href, title)
    if not links:
        raise ValueError("no article links found on page (may need JavaScript)")
    key = hashlib.sha1(url.encode()).hexdigest()[:12]
    before = set(seen.get(key, []))
    seen[key] = list(links)[:400]
    if not before:
        return [], f"page ok, first run: {len(links)} links saved as a baseline"
    new = [{"title": t, "url": u, "published": None, "summary": ""} for u, t in links.items() if u not in before]
    return new[:MAX_ITEMS], f"page ok ({len(links)} links, {len(new)} new)"


def from_gnews(query):
    """Google News search RSS for the last two days: reaches sites that block direct reading."""
    url = "https://news.google.com/rss/search"
    r = requests.get(url, params={"q": f"{query} when:2d", "hl": "en-AU", "gl": "AU", "ceid": "AU:en"},
                     headers=UA, timeout=30)
    r.raise_for_status()
    feed = feedparser.parse(r.content)
    items = []
    cutoff = NOW - timedelta(hours=WINDOW_HOURS)
    for e in feed.entries:
        when = entry_time(e)
        if not when or when < cutoff:
            continue  # Google sometimes returns old evergreen pages
        if len(items) >= MAX_ITEMS:
            break
        src = (e.get("source") or {}).get("title", "")
        title = text(e.get("title", ""), 220)
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        items.append({"title": title, "url": e.get("link", ""), "published": when.isoformat() if when else None,
                      "summary": "", "publisher": src, "via": "google-news"})
    return items, f"google news ok ({len(feed.entries)} results)"


ASX_KEYWORDS = re.compile(r"contract|award|offtake|agreement|order|guidance|upgrade|downgrade|placement|capital raising|"
                          r"entitlement|acquisition|takeover|scheme|merger|divest|strategic|partnership|approval|fda|tga|"
                          r"trial|results|record|first|production|commission|resource|reserve|discovery|defence|data cent|"
                          r"government|grant|funding|investment|binding|memorandum|supply|licen[cs]e", re.I)
ASX_ROUTINE = re.compile(r"appendix|change (in|of) (substantial|director)|becoming a substantial|ceasing to be|"
                         r"notice of (annual|general|extraordinary)|cessation of securities|issue of securities|results of (meeting|agm|entitlement)|cleansing|"
                         r"application for quotation|proposed issue|notification regarding|update - |daily fund|"
                         r"net tangible|\\bnta\\b|top 20|constitution|letter to shareholders|presentation|"
                         r"trading halt|pause in trading|reinstatement|suspension|dividend|distribution (reinvestment|announcement|rate|payment)|estimated distribution|reinvestment|"
                         r"annual report|corporate governance|minis|warrant|instalment|information memorandum|"
                         r"\\bpds\\b|product disclosure|completion of (retail|institutional)|tranche|closing date|"
                         r"scheme consideration|scheme booklet|scheme legally|despatch|quarterly (activities|cash)|"
                         r"buy-back|on-market|investor (webinar|briefing)|conference call|section 708", re.I)
ASX_STRONG = re.compile(r"contract|award|offtake|discovery|milestone|approval|fda|tga|guidance|upgrade|downgrade|"
                        r"acquisition|takeover|binding|record|first|order|strategic|defence|data cent|government|grant", re.I)


def from_asx(_cfg=None):
    """Yesterday's and today's ASX announcements, filtered to price-sensitive or newsworthy ones."""
    names = {}
    try:
        names = {m["code"]: m["name"] for m in json.loads((ROOT / "data" / "asx200.json").read_text())}
    except Exception:
        pass
    rows = []
    for path in ("prevBusDayAnns.do", "todayAnns.do"):
        r = get("https://www.asx.com.au/asx/v2/statistics/" + path)
        soup = BeautifulSoup(r.text, "html.parser")
        for tr in soup.select("table tr"):
            tds = tr.find_all("td")
            a = tr.find("a", href=True)
            if len(tds) < 3 or not a:
                continue
            code = tds[0].get_text(" ", strip=True).upper()
            if not code.isalnum() or len(code) > 5:
                continue
            title = re.sub(r"\s+\d+ pages?\s+[\d.]+\s*[KM]B\s*$", "", text(a.get_text(" ", strip=True), 240)).strip()
            sensitive = bool(tr.find("img")) or "price sensitive" in str(tr).lower()
            when = tds[1].get_text(" ", strip=True)
            rows.append((code, title, sensitive, when, urljoin("https://www.asx.com.au", a["href"])))
    if not rows:
        raise ValueError("no announcement rows found")
    keep, seen_titles = [], set()
    for code, title, sens, when, url in rows:
        bare = re.sub(r"^([A-Z0-9]{2,5}:\s*)+", "", title).strip().lower()
        if ASX_ROUTINE.search(title) or bare in seen_titles:
            continue
        seen_titles.add(bare)
        if not (sens or ASX_KEYWORDS.search(title)):
            continue
        big = code in names
        score = (3 if big else 0) + (1 if sens else 0) + (2 if ASX_STRONG.search(title) else 0) + (1 if ASX_KEYWORDS.search(title) else 0)
        label = f"{code}" + (f" ({names[code]})" if big else "")
        keep.append((score, {"title": f"{label}: {title}", "url": url, "published": None,
                             "summary": ("price sensitive; " if sens else "") + ("ASX 200; " if big else "") + when,
                             "code": code, "price_sensitive": sens, "asx200": big}))
    keep.sort(key=lambda x: -x[0])
    items = [k for _, k in keep[:40]]
    return items, f"asx ok ({len(rows)} announcements, {len(keep)} kept, {len(items)} shown)"


def from_ctgov(_cfg=None):
    """Phase 3 trials with results newly posted, and newly registered phase 3 trials, on ClinicalTrials.gov."""
    since = (NOW - timedelta(days=3)).strftime("%Y-%m-%d")
    items = []
    for field, label in (("ResultsFirstPostDate", "results posted"), ("StudyFirstPostDate", "new phase 3 trial")):
        r = get("https://clinicaltrials.gov/api/v2/studies?" + urlencode({
            "filter.advanced": f"AREA[{field}]RANGE[{since},MAX] AND AREA[Phase]PHASE3 AND AREA[LeadSponsorClass]INDUSTRY",
            "fields": "NCTId,BriefTitle,LeadSponsorName,Condition", "pageSize": 15, "sort": f"{field}:desc"}))
        for st in r.json().get("studies", []):
            ps = st.get("protocolSection", {})
            nct = ps.get("identificationModule", {}).get("nctId", "")
            title = ps.get("identificationModule", {}).get("briefTitle", "")
            sponsor = ps.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name", "")
            if nct:
                items.append({"title": f"{sponsor}: {title} ({label})", "url": f"https://clinicaltrials.gov/study/{nct}",
                              "published": None, "summary": ", ".join(ps.get("conditionsModule", {}).get("conditions", [])[:3])})
    return items, f"clinicaltrials.gov ok ({len(items)} studies)"


def attempt(a, seen):
    if "feed" in a:
        return from_feed(a["feed"], SEC_UA if a.get("sec") else UA)
    if "podcast" in a:
        return from_podcast(a["podcast"], a.get("by", ""))
    if "sec_cik" in a:
        return from_sec(a["sec_cik"])
    if "page" in a:
        return from_page(a["page"], seen)
    if "gnews" in a:
        return from_gnews(a["gnews"])
    if a.get("special") == "asx":
        return from_asx(a)
    if a.get("special") == "ctgov":
        return from_ctgov(a)
    raise ValueError("no feed, page, podcast or sec_cik given")


def sweep(src, seen):
    started = time.time()
    if src.get("gmail"):
        items, note, status = [], "email-only newsletter: read it from Gmail", "skipped"
    else:
        errors, quiet = [], None
        attempts = src.get("try") or [src]
        for i, a in enumerate(attempts):
            try:
                items, note = attempt(a, seen)
                status = "ok"
                if not items and i < len(attempts) - 1 and "first run" not in note:
                    errors.append(f"{note}, nothing in the last {WINDOW_HOURS}h")
                    quiet = quiet or note
                    continue  # stale feed: try the next route
                break
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {str(exc)[:120]}")
        else:
            if quiet:  # a route worked but had nothing new: that is a quiet source, not a broken one
                items, note, status = [], f"{quiet}, nothing in the last {WINDOW_HOURS}h", "ok"
            else:
                items, note, status = [], " | ".join(errors), "error"
    return {"name": src["name"], "sections": src.get("sections", []), "access": src.get("access", "free"),
            "home": src.get("page") or src.get("feed") or "", "status": status, "note": note,
            "fallback": src.get("fallback", ""), "tier": src.get("tier", "news"),
            "seconds": round(time.time() - started, 1), "items": items}


def decode_links(results, budget_seconds=90):
    """Swap Google News redirect links for the publisher's own URL, within a time budget."""
    if gnewsdecoder is None:
        return 0
    todo = [it for r in results for it in r["items"] if it.get("via") == "google-news" and "news.google.com" in it.get("url", "")]
    done, start = 0, time.time()

    def one(it):
        if time.time() - start > budget_seconds:
            return 0
        try:
            res = gnewsdecoder(it["url"], timeout=15)
            if res.get("status") and str(res.get("decoded_url", "")).startswith("https://"):
                it["google_url"], it["url"] = it["url"], res["decoded_url"]
                return 1
        except Exception:
            pass
        return 0

    with ThreadPoolExecutor(max_workers=4) as pool:
        done = sum(pool.map(one, todo))
    return f"{done}/{len(todo)} Google News links resolved"


def main():
    config = json.loads(CONFIG.read_text())["sources"]
    seen = json.loads(SEEN.read_text()) if SEEN.exists() else {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda s: sweep(s, seen), config))
    decoded = decode_links(results)
    ok = sum(r["status"] == "ok" for r in results)
    total_items = sum(len(r["items"]) for r in results)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"fetched_at_utc": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
                               "window_hours": WINDOW_HOURS,
                               "summary": {"sources": len(results), "ok": ok, "items": total_items, "links": decoded},
                               "sources": results}, indent=1, ensure_ascii=False))
    SEEN.write_text(json.dumps(seen))
    print(f"{ok}/{len(results)} sources ok, {total_items} items")
    for r in results:
        print(f"  [{r['status']}] {r['name']}: {r['note']} ({len(r['items'])} items)")
    if ok == 0:
        sys.exit("every source failed")


if __name__ == "__main__":
    main()
