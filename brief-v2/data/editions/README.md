# Editions — format

One JSON file per edition: `data/editions/<YYYY-MM-DD>.json`, listed in
`index.json` (newest first is not required — the page sorts by date).
The page fetches at most the 30 most recent listed editions.

## Edition fields

| Field | Type | Notes |
|---|---|---|
| `date` | `"2026-12-09"` | Edition date (Sydney). |
| `generated_at` | string | Free text, e.g. `"9 Dec 2026, 6:30am AEDT"`. Shown under the title. |
| `sample` | bool | Omit for real editions. `true` shows a SAMPLE banner. |
| `topline` | string[3] | The three bullets that matter most. |
| `coverage` | `{sources_ok, sources_missed[]}` | From the source sweep; shown in the meta line. |
| `sections` | array | In order: Australian macro, US macro, China macro and politics, Global macro, Tech and AI, Defence, industry and geopolitics, Energy, Commodities, Health, Water. Each: `{name, summary, checked[], items[], quick[]}`. |
| `calendar` | array | Week ahead: `{date, event, why}`. |
| `zoom` | object | Sundays only: `{summary, surprises[], themes[{theme, stage, note, move}]}`. |
| `signals` | array | `{id, theme, signal, why, strength: Weak\|Building\|Strong, horizon, winners[], picks[], losers[], confirm, kill, source}`. |
| `radar` | array | Edge signals: `{id, type, headline, note, source, url, archive?}`. |
| `on_ideas` | array | Follow-ups on logged ideas: `{text, source, url}`. |
| `watch_changes` | array | `{theme, stage, why}`. |
| `dashboard` / `breadth` | optional | If present, the edition's own market snapshot is used. If absent, the page always shows the **live** `data/markets.json` / `data/breadth.json` instead. |

## Story item fields

`{id, headline, body, theme?, so_what?, source: {name, url, access}}`
`access` is one of `free`, `paywalled`, `Apple News+`, `NYT subscription`,
`PressReader`, `opinion`. A paywalled source may also carry
`archive: {name, url}` — a **verified** archived copy only, never guessed.

## Quick hits

`{id?, headline, note?, so_what?, source, url, access?, archive?}`

## Linking rules (reader's decisions)

- No Google News links anywhere.
- Subscriptions first: Apple News+ (WSJ, The Australian, The Times, …),
  NYT direct.
- Other paywalled sources: original link + a verified Ghost Archive (or
  similar) copy only where one actually exists; otherwise the page says
  "no archived copy". Never invent an archive URL.
- No Gmail / email content in editions.
- Iron ore is not in the markets dashboard (19 markets).
