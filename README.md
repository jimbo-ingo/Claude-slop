# Claude-slop

## Market data for the Daily Brief

`scripts/fetch_markets.py` pulls 20 markets from Yahoo Finance (via `yfinance`) and writes `data/markets.json`: latest level, change on the previous close, whether the bar is a finished close or still trading, and about 3 months of daily closes.

GitHub Actions (`.github/workflows/markets.yml`) runs it every day at 18:20 and 21:20 UTC (5:20am and 8:20am Sydney in summer) and commits the file. The Daily Brief reads it from:

https://raw.githubusercontent.com/jimbo-ingo/Claude-slop/main/data/markets.json

To run it by hand: Actions tab → "Fetch market data" → Run workflow.

## News-source sweep for the Daily Brief

`scripts/fetch_sources.py` reads `config/sources.json` (about 55 sources: central banks, statistics agencies, bank research, think tanks, newsletters, podcasts) and writes `data/sources.json` with what each published in the last 48 hours. It reads RSS feeds, finds podcasts on Apple Podcasts, and for pages without a feed lists article links that are new since the last run. Every source gets a status; sources marked `fallback: search` block automated reads, so the brief searches them instead.

GitHub Actions (`.github/workflows/sources.yml`) runs it at 18:05 and 21:05 UTC (5:05am and 8:05am Sydney in summer).

To add a source, add a line to `config/sources.json`.
