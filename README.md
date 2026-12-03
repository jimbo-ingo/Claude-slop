# Claude-slop

## Market data for the Daily Brief

`scripts/fetch_markets.py` pulls 20 markets from Yahoo Finance (via `yfinance`) and writes `data/markets.json`: latest level, change on the previous close, whether the bar is a finished close or still trading, and about 3 months of daily closes.

GitHub Actions (`.github/workflows/markets.yml`) runs it every day at 18:20 and 21:20 UTC (5:20am and 8:20am Sydney in summer) and commits the file. The Daily Brief reads it from:

https://raw.githubusercontent.com/jimbo-ingo/Claude-slop/main/data/markets.json

To run it by hand: Actions tab → "Fetch market data" → Run workflow.
