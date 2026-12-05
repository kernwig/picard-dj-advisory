# DJ Advisory — Session Handoff

> Updated 2026-12-04. Use this document to resume work on milestone 7 (auto-analyze on match) without re-reading the full conversation history.

---

## Project

**Name:** DJ Advisory  
**Type:** MusicBrainz Picard 3.0.5 plugin  
**Repo:** `/Users/adamfanello/dev/bdp/picard-dj-advisory/` on `git@github.com:kernwig/picard-dj-advisory.git`, branch `main`  
**Rule:** never `git push` — user pushes manually.  
**Latest commit:** `616c887` "Debug logging throughout; fix evidence quoting in review dialog; warn once when chart DB is missing"

---

## What the plugin does

Writes a 4-character code plus human-readable details into the ID3 COMM (comment) tag so that a DJ can quickly scan tracks in Mixxx.

**Code positions:**

| Pos | Meaning | Values |
|-----|---------|--------|
| 1 | Best weekly chart peak | `1`–`9`, `-` (never charted), `?` (no chart DB) |
| 2 | Lyric profanity/clean | `P` profanity, `C` clean, `-` instrumental |
| 3 | Substance references | value from theme system, `-` none/instrumental, `?` no API key |
| 4 | Mature themes | value from theme system, `-` none/instrumental, `?` no API key |

**Comment format:** `<code> <details>[ / <existing comment>]`  
**Details examples:** `1987#3Hot`, `1987YE#24Hot`, `F**`, substances, themes, `NoLyrics`/`Instrumental`/`Unchecked`

---

## Environment

- **Platform:** macOS (dev/test), Windows 11 (primary user)
- **Python:** 3.10-compatible code; `.venv` uses Python 3.15
- **Dependencies:** Python stdlib + PyQt6 + Picard API only
- **Picard data folder:** `/Users/adamfanello/Library/Application Support/MusicBrainz/Picard/`
- **Plugin data folder:** `/Users/adamfanello/Library/Application Support/MusicBrainz/Picard/dj-advisory/`
- **Charts DB path:** `…/dj-advisory/charts.db` (created by the first import; position 1 shows `?` until then)
- **Cache DB at:** `…/dj-advisory/cache.db`
- **Tests:** `tests/pytest.ini` makes `tests/` pytest rootdir; run with `.venv/bin/python -m pytest tests`; 185 tests pass with quote highlighting

---

## Key source files

```
picard-dj-advisory/
  __init__.py           entry point; registers menu actions and options page
  analyzer.py           Qt driver for job queue; Analyzer class
  lyrics.py             LRCLIB async lookup via Picard web service
  themes.py             Claude Messages API POST with retry/backoff
  paths.py              data_dir(), cache_path(), chart_db_path()
  settings.py           DEFAULT_CLAUDE_MODEL = "claude-haiku-5-5", api_key()
  options_page.py       DJAdvisoryOptionsPage with Test connection button
  core/
    analysis.py         evaluate(), Evaluation dataclass, TrackInfo
    lrclib.py           get_params(), search_params(), plain_text(), best_search_result()
    themes.py           request_body(), SYSTEM_PROMPT, parse_response(), SCHEMA
    chartdb.py          match(), parse_utdata_hot100(), parse_chartscraper(),
                        parse_wikipedia_year_end(), create_schema()
    comment.py          build_code(), build_comment(), Findings, WeeklyPeak,
                        YearEndRank, CHART_ORDER
    cache.py            Cache class, clear_override()
    jobs.py             JobQueue, GROUP_WINDOW=2.0, PROGRESS_THRESHOLD=10,
                        CONFIRM_THRESHOLD=22
    language.py         Detector with spans() for highlighting
    highlight.py        punctuation-insensitive quote matching and highlight priorities
  ui/
    review_dialog.py    ReviewDialog; quote highlighting and drugs/alcohol labels
  docs/
    plan.md             full milestone plan
    ui-design.md        mermaid diagrams
    research/           this file + billboard-data.md
  MANIFEST.toml         uuid 47522031-84d9-403f-8678-54acb4c68401
                        api ["3.0"], license GPL-3.0-or-later
```

**Milestone 6 files:** `billboard.py`, `core/chartimport.py`, `ui/progress_window.py`

---

## Completed milestones (0–6)

| # | Summary |
|---|---------|
| 0 | Research: billboard sources, chart data decisions |
| 1 | Core logic: comment format, code builder, chart matching, fuzzy match |
| 2 | Plugin skeleton: Picard registration, options page, Advisory column |
| 3 | Comment pipeline: lyrics → profanity detection → Analyze + Review dialog |
| 4 | Full lyrics integration: LRCLIB, LRC parsing, word highlighting |
| 5 | Theme classification: Claude API, quote display, Test connection button |
| 6 | Billboard import: sequential downloads, progress/cancel UI, temporary DB build, atomic replacement |

User-confirmed working: Advisory column, Mixxx search/tags, long comments, Review dialog, theme detection, debug logging.

---

## Current state

The import flow is implemented and offscreen-smoke-tested. `charts.db` is still absent until the user runs **Tools > DJ Advisory > Import Billboard Data…** or clicks **Import / Update** in the options page; until then position 1 shows `?`.

```
I: DJ Advisory: no Billboard data at …/dj-advisory/charts.db, so the first code character is '?'
```

---

## Milestone 6 implementation

`billboard.py` downloads the utdata Hot 100 CSV, the six verified `ChartScraper_data/` CSVs, and Wikipedia year-end pages through Picard's web service. Downloads are sequential, each has its own deadline, and year-end requests are spaced two seconds apart. The worker builds `charts.db.tmp`; on the main thread the analyzer connection is closed before the file is atomically installed. Cancellation and required-source failures keep the existing database intact, and incomplete year-end pages are skipped and recorded. The next Analyze reopens the replacement database automatically.

### Picard web service API

```python
# GET
tagger.web_service.get_url(
    url="https://…",
    unencoded_queryargs={},   # optional
    headers={},               # optional
    handler=my_handler,       # (document, reply, error) → None
)

# Handler signature
def my_handler(document, reply, error):
    # document: bytes or parsed (depends on content-type)
    # reply: QNetworkReply
    # error: bool
    ...
```

Picard auto-retries 429/503 and silently drops timed-out requests. Implement your own deadline/cancel logic.

### Key design decisions

- Downloads run on the **main thread** via Picard's async web service (same pattern as `lyrics.py` and `themes.py`).
- Use a `QTimer` for the ~2 s spacing between Wikipedia year-end requests.
- On cancel, set a flag checked in each callback; do not `os.replace()` the temp file.
- Chart names in `CHART_ORDER` (from `core/comment.py`): `Hot`, `Country`, `R&B/Hip-Hop`, `Latin`, `Pop`, `Rock`, `Dance/Electronic`.
- Fuzzy matching thresholds: TITLE 0.90, ARTIST 0.88; number constraint enforced.

---

## Upcoming milestones

| # | Summary |
|---|---------|
| 7 | Auto-analyze on match via `register_file_post_addition_to_track_processor` |
| 8 | Progress window for runs >10; confirmation dialog for runs >22 uncached |

---

## Misc decisions / constraints

- Python 3.10 compatible (no `match`, no `|` union types in older style)
- `difflib` for fuzzy matching (no third-party deps)
- Claude model: `claude-haiku-5-5`, effort `low`, structured output, system prompt cached (ephemeral), no `temperature`
- Existing comment: read from in-memory metadata (not `orig_metadata`)
- ID3v1 kept; junk comments dropped; no backup feature
- Word lists: copy on first edit with warning; default keeps updating until copied
- Run thresholds: confirm >22 tracks, show progress >10 tracks; auto-analyze on by default
- Cancel in Review dialog: prevents file edits, not cache writes
- Remixes fall back to original's chart history if remix didn't chart
- Genre charts end 2018-12-31; note limits in README

---

## How to run tests

```bash
cd /Users/adamfanello/dev/bdp/picard-dj-advisory
.venv/bin/python -m pytest tests
```

Expected: 185 tests pass with quote highlighting.
