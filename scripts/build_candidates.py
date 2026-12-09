"""Build the rolling candidates list for the Daily Brief.

Reads data/sources.json (the latest sweep) and merges its items into
data/candidates.json, a deduplicated long list the morning edition run
picks from. Nothing here judges stories — it only collects, dedupes and
prunes, so the 6am run sees everything published in the last 48 hours,
whenever in the day it appeared.

- Dedupe key: normalised URL (lowercased, trailing slash stripped).
- first_seen_utc: when this URL first appeared in a sweep (kept across runs).
- Prune: items whose first_seen is older than RETENTION_HOURS, or whose
  published date is older than 72h when known.
- Cap: 2,500 items, newest first_seen first.
- The file is a plain JSON list the edition run reads directly; the sweep
  itself (data/sources.json) is left untouched.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "data" / "sources.json"
OUT = ROOT / "data" / "candidates.json"
RETENTION_HOURS = 48
MAX_ITEMS = 2500
NOW = datetime.now(timezone.utc)


def parse_time(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def norm_url(u):
    try:
        p = urlparse((u or "").strip().lower())
        return f"{p.netloc}{p.path.rstrip('/')}" + (f"?{p.query}" if p.query else "")
    except Exception:
        return (u or "").strip().lower()


def main():
    sweep = json.loads(SOURCES.read_text())
    raw = json.loads(OUT.read_text()) if OUT.exists() else []
    existing = raw.get("candidates", []) if isinstance(raw, dict) else raw
    by_url = {norm_url(c.get("url")): c for c in existing if c.get("url")}
    added, seen_again = 0, 0
    for src in sweep.get("sources", []):
        for it in src.get("items", []):
            url = (it.get("url") or "").strip()
            if not url:
                continue
            key = norm_url(url)
            if key in by_url:
                by_url[key]["last_seen_utc"] = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
                seen_again += 1
                continue
            by_url[key] = {
                "title": it.get("title", ""),
                "url": url,
                "published": it.get("published"),
                "summary": it.get("summary", ""),
                "source": src.get("name", ""),
                "tier": src.get("tier", "news"),
                "sections": src.get("sections", []),
                "access": src.get("access", "free"),
                "first_seen_utc": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "last_seen_utc": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            added += 1
    cutoff = NOW - timedelta(hours=RETENTION_HOURS)
    kept = []
    for c in by_url.values():
        first = parse_time(c.get("first_seen_utc")) or NOW
        pub = parse_time(c.get("published"))
        if first < cutoff:
            continue
        if pub and pub < NOW - timedelta(hours=72):
            continue
        kept.append(c)
    kept.sort(key=lambda c: c.get("first_seen_utc", ""), reverse=True)
    kept = kept[:MAX_ITEMS]
    OUT.write_text(json.dumps({
        "updated_at_utc": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "retention_hours": RETENTION_HOURS,
        "summary": {"total": len(kept), "added_this_run": added, "seen_again": seen_again,
                    "sweep_fetched_at_utc": sweep.get("fetched_at_utc"),
                    "sweep_sources_ok": sweep.get("summary", {}).get("ok")},
        "candidates": kept,
    }, indent=1, ensure_ascii=False))
    print(f"{len(kept)} candidates (+{added} new, {seen_again} seen again)")


if __name__ == "__main__":
    main()
