# Daily Brief v2

A self-contained, single-file brief page. No build step, no server, no
external dependencies: all CSS/JS is inline, all data comes from files in
this repo (`jimbo-ingo/Claude-slop`).

## Where it goes in the repo

Push this whole `brief-v2/` folder to the repo root, so the repo has:

```
brief-v2/index.html                  <- the page
brief-v2/data/editions/index.json    <- edition list
brief-v2/data/editions/2026-12-09.json  <- sample edition (delete when real ones land)
brief-v2/data/editions/README.md     <- edition JSON format
data/markets.json                    <- already in the repo (GitHub Actions)
data/breadth.json                    <- already in the repo
data/sources.json                    <- already in the repo
```

## Viewing

Enable GitHub Pages for the repo (Settings → Pages → Deploy from branch,
`main`, `/ (root)`), then open:

`https://jimbo-ingo.github.io/Claude-slop/brief-v2/`

Or serve the repo root locally (`python3 -m http.server` in the repo root)
and open `/brief-v2/`. Opening `index.html` directly from disk (`file://`)
will **not** work — `fetch()` cannot read the JSON files that way.

## How it reads data

The page tries, in order, a relative path then the repo's raw files:

- Markets: `../data/markets.json` → `data/markets.json` →
  `raw.githubusercontent.com/jimbo-ingo/Claude-slop/main/data/markets.json`
- Breadth, sources: same pattern.
- Editions: `data/editions/index.json` (inside `brief-v2/`) → raw fallback.

Markets are always the live file (19 markets — iron ore removed). An
edition's own `dashboard`/`breadth`, if present, is used instead.

## Ideas and watchlist

Saved in the browser's localStorage on that device only — they do not
sync between phones. CSV export is a plain browser download.

## Publishing a new edition

Write `brief-v2/data/editions/<YYYY-MM-DD>.json` (see
`data/editions/README.md` for the format), add it to `index.json`, commit.
The next page load picks it up. No workflow change is needed for this;
a future Action could generate the edition JSON automatically.
