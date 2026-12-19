# Phase 0: Billboard Data Research

Research date: 2026-11-24. Every number below was measured by downloading the data, unless marked otherwise.

## Summary

| Need | Best open source | Coverage | Status |
|---|---|---|---|
| Hot 100, weekly | `utdata/rwd-billboard-data` | 1958-08-04 to the current week, updated weekly | **Use** |
| Hot 100, year-end | Wikipedia's yearly "Billboard Year-End Hot 100 singles of YYYY" pages | 1959-2025; each new year appears in December | **Use** |
| Genre charts, weekly | `pdp2600/chartscraper` | Six genre charts, from each chart's start to **2018-12-31**, then nothing | **Use**, with the limit stated in the README |
| Genre charts, year-end | None found | Wikipedia has scattered pages for a few charts and years | Not available as a list |
| Genre charts after 2018, year-end genre ranks, song genres | Each song's own Wikipedia article (added December 2026) | Whatever the article's chart tables list | **Use**, per song, during Analyze |

Billboard's own site is not a usable source. Its historical charts are behind a paywall (Billboard Pro), as the `utdata` maintainer notes, and scraping it would likely conflict with its terms. Kaggle datasets need a logged-in account, so a plugin can't download them.

**The main gap:** no open source has genre charts after 2018. Song articles on Wikipedia fill part of it, song by song (see [Wikipedia Song Articles](#wikipedia-song-articles)).

## Weekly Hot 100

### Primary: `utdata/rwd-billboard-data`

- **File:** `https://raw.githubusercontent.com/utdata/rwd-billboard-data/main/data-out/hot-100-current.csv` (20.7 MB).
- **Columns:** `chart_week, current_week, title, performer, last_week, peak_pos, wks_on_chart, wks_at_no1`.
- **Measured coverage:** 356,500 rows, 3,565 weekly charts from 1958-08-04 to 2026-11-28, and 32,809 distinct performer + title pairs. No missing weeks: the one gap longer than 10 days (1961-12-25 to 1962-01-06) is when Billboard moved its chart date from Monday to Saturday.
- **Maintenance:** a GitHub Action scrapes each new chart weekly. The repo was last updated 2026-11-24. The code is MIT-licensed; the chart data itself belongs to Billboard.
- **Known errors:** the maintainer documents a few duplicate entries (e.g. 1961 "Every Beat of My Heart" credited twice, 1970 Brook Benton). They are minor.

### Secondary: `mhollingshead/billboard-hot-100`

- **File:** `all.json` (44 MB), one object per chart with `song, artist, this_week, last_week, peak_position, weeks_on_chart`.
- **Coverage:** 1958-08-04 to 2026-11-28, updated daily.
- **License:** none stated.
- The plugin doesn't use it. If the primary source stops working, the plugin will be updated to import this one instead. Its fields map directly: each chart object's `date` to `chart_week`, and within it `song` to `title`, `artist` to `performer`, `this_week` to the position, `peak_position` and `weeks_on_chart` as-is.

## Year-End Hot 100

### Source: Wikipedia

- **Pages:** "Billboard Year-End Hot 100 singles of YYYY", 1959-2025. The 1958 page redirects to a pre-Hot 100 "top 50" list, so 1959 is the first year. The 2026 page doesn't exist yet; Billboard publishes the year-end chart in December.
- **Fetch (since December 2026):** the page source (wikitext) through the MediaWiki Action API, `action=query&titles=<up to 50 titles>&prop=revisions&rvprop=content&rvslots=main&redirects=1`, with an identifying User-Agent. One request fetches up to 50 pages (the API's limit), so 1959-2025 takes two requests instead of 67. A 50-title request was checked to return all 50 pages' source in one response.
- **Parse:** the wikitext tables, read by the same code as song articles (`core/wikitext.py`). The 2024 and 2025 pages write each cell on its own line (`| scope="row" | 1` then `| "[[Lose Control (Teddy Swims song)|Lose Control]]" || [[Teddy Swims]]`); older pages write a row on one line (`|1 || "[[…]]" || [[…]]`). Both are table cells to the shared reader.
- **Before December 2026** the import read the rendered HTML from `https://en.wikipedia.org/api/rest_v1/page/html/<title>`, one page at a time with a 2-second pause, because `action=parse` returned "too many requests" after a few quick calls. The batched `action=query` reads replaced it, and the HTML reader was removed.
- **Measured (HTML, November 2026):** all 67 pages (1959-2025) parse to 100 distinct ranks. The saved 2024 and 1975 wikitext pages each give 100 rows with ranks 1-100.
- **Quirks the parser must handle:**
  - Rows with only 2 cells, in 24 of the 67 years. The artist cell spans several rows when an artist has consecutive ranks, so the artist carries over from the row above.
  - 1969 has 101 ranked rows for 100 ranks, likely a tie or a split double A-side. Keep both rows.
  - Double A-sides in one title cell, such as `"Candle in the Wind 1997" / "Something About the Way You Look Tonight"`. Split on `" / "` and index each title.
  - Titles are wrapped in quotes, and artists use "featuring" and "and" (e.g. "Coolio featuring L.V.").
- **Import time:** two requests for all 67 pages (formerly about 3 minutes, one page at a time).
- **License:** Wikipedia text is CC BY-SA 4.0. Each user's plugin downloads the pages for that user's own use; nothing is redistributed.

## Weekly Genre Charts

### Source: `pdp2600/chartscraper`

- **Files:** `ChartScraper_data/*.csv` in the repo, GPL-3.0.
- **Columns:** `ranking, artist, title, last_week_rank, peak_position, weeks_on_chart, chart_date`.
- **Frozen:** the repo was last updated 2019-02-05. Every file ends at the last chart of 2018.
- **One file name is misleading:** `All_Country_Songs_from_2011-04-09_to_2018-12-31.csv` actually starts in 1958.

| Billboard chart (current name) | Short name | Measured coverage | Songs | Download |
|---|---|---|---|---|
| Hot Country Songs | `Country` | 1958-10-20 to 2018-12-31 | 12,436 | 10.6 MB |
| Hot R&B/Hip-Hop Songs | `R&B/Hip-Hop` | 1958-10-20 to 2018-12-29 | 14,361 | 10.5 MB |
| Hot Latin Songs | `Latin` | 1986-09-20 to 2018-12-29 | 6,271 | 5.3 MB |
| Pop Airplay (formerly Pop Songs) | `Pop` | 1992-10-03 to 2018-12-29 | 3,610 | 3.7 MB |
| Hot Rock & Alternative Songs (formerly Hot Rock Songs) | `Rock` | 2009-06-20 to 2018-12-29 | 2,280 | 1.6 MB |
| Hot Dance/Electronic Songs | `Dance/Electronic` | 2013-01-26 to 2018-12-29 | 1,499 | 1.2 MB |

Each file has no missing weeks within its range. Each chart's start date is its real start (Hot Rock Songs began in 2009, for example), except that the R&B and Country charts go back further than this data under older names.

The repo also has album charts and the YouTube and Japan Hot 100 charts, which don't fit the plan.

"Mainstream Rock", once used as an example in `ui-design.md`, is not available; the example now uses R&B/Hip-Hop.

### Trade-off

Including these charts gives older songs genre chart entries, which matters most for country and R&B. But:
- A country #1 from 1995 would show `1995#1Country`, while a country #1 from 2022 shows only its Hot 100 entry, or nothing if it didn't make the Hot 100.
- The code's first character is the best weekly peak across all charts, so the same is true there: `1` for the 1995 song, possibly `-` for the 2022 song.
- The review dialog can say "genre chart data ends in 2018" so the gap is visible.

## Chart Short Names

The Hot 100 is `Hot`. No other short name starts with "Hot". The short name stays the same when Billboard renames a chart (the R&B chart has also been called "Hot R&B Sides", "Hot Soul Singles", and "Hot Black Singles"). The comment writes the R&B/Hip-Hop chart as `R&B`; the short name itself is unchanged in the database, the cache and saved overrides.

| Chart | Short name |
|---|---|
| Billboard Hot 100 | `Hot` |
| Hot Country Songs | `Country` |
| Hot R&B/Hip-Hop Songs | `R&B/Hip-Hop` |
| Hot Latin Songs | `Latin` |
| Pop Airplay | `Pop` |
| Hot Rock & Alternative Songs | `Rock` |
| Hot Dance/Electronic Songs | `Dance/Electronic` |

## Wikipedia Song Articles

Added December 2026. Most charting songs have an English Wikipedia article whose **Weekly charts** and **Year-end charts** tables list chart placements by country. The plugin reads them during Analyze; the rules are in `plan.md` (Wikipedia section).

- **Coverage:** whatever the article lists. Modern articles usually give the Hot 100 and the main genre and airplay charts, weekly and year-end. Older ones often give only the Hot 100 and the genre chart the song was known for.
- **Row formats:** `{{single chart|<ID>|<position>|…}}` templates (IDs from Wikipedia's `Module:Music chart/single.json`), the newer `{{Year-end single chart}}`, and hand-written rows such as `US ''Billboard'' Hot Country Singles`. Billboard's chart names changed often, so the plugin maps former names (Hot Black Singles, Modern Rock Tracks, Easy Listening) to the short names.
- **Years:** the table header gives the year (`Chart (2024)`). Many tables cover two years (`Chart (2019–2020)`); the first year is used and marked approximate.
- **Several recordings on one page:** standards such as "Misty" have a section and infobox per notable recording. Some hits have a second infobox by the same artist, for a remix ("Despacito", under `===Justin Bieber remix===`) or a re-recording ("Shake It Off", under `== "Shake It Off (Taylor's Version)" ==` with that infobox name). The original's infobox is in the lead and its heading and name have no remix or version words, which is how the parser tells them apart.
- **Live check, 2026-12-17:** the plugin's request code was run against the live API for 17 songs from 1959 to 2024. 15 gave their articles' US Billboard rows; "Despacito" and "Shake It Off" gave none without an API key, for the reason above, until the original-version rule was added on 2026-12-18. Despacito's US Hot Latin Songs row is labeled without "Billboard", so a known Billboard chart name is enough unless another publisher is named. "I Will Always Love You" by Whitney Houston is its own article, "I Will Always Love You (Whitney Houston recording)", ranked ninth in the search; the search returns ten results for that reason.
- **Rate limits:** a script that sent Action API requests half a second apart without a contact address in its User-Agent got HTTP 429 after about ten requests. With the plugin's User-Agent and 1.5 seconds between requests there were none. Picard keeps requests to one host at least a second apart and retries 429 replies with backoff.

## Findings for Matching

Measured on the 11,333 distinct Hot 100 performer strings:

| Credit pattern | Performer strings |
|---|---|
| `Featuring` | 2,688 |
| ` & ` | 2,015 |
| `, ` | 434 |
| `And` | 305 |
| `With` | 221 |
| ` x ` | 117 |
| `+` | 26 |
| `feat.` | 23 |

- **Try the whole credit first, then split it.** Many `&` and `And` credits are one act, such as "Simon & Garfunkel" or "Hootie & The Blowfish". Splitting them first would break those matches.
- **Parenthetical titles:** 2,142 of 27,152 Hot 100 titles have one. The most common is `(Taylor's Version)` (77 titles). Billboard charts those separately, so keeping the marker (as the plan decided) matches Billboard's own practice. Others include `(Part 1)` and `(From "Boomerang")`. Strip "From ..." soundtrack notes; keep part numbers.
- **Year of a peak:** Billboard dates each chart by its issue date, which runs ahead of the sales week. So a peak in the last week of December can carry the next year's date. Use the issue date's year, as the chart does.

## Size and Import

- **Downloads:** about 21 MB (Hot 100) plus about 33 MB (six genre charts, if included) plus 67 Wikipedia pages, fetched in two requests.
- **Local database:** the import keeps, per song and chart, the peak, the first date at the peak, weeks on chart, and year-end ranks. Measured on the full data: 73,290 weekly entries, 6,732 year-end entries, and 95,208 matching keys, in a **15 MB** SQLite file.
- **Import time, measured:** parsing and aggregating all weekly charts takes about 2 seconds. Downloading the 67 year-end pages takes 3-6 minutes, depending on how much Wikipedia slows the requests.
- **Matching time, measured:** 0.3 ms per track on average, 1.5 ms at worst, over 20 test tracks. Matching won't slow Picard down.
- **Tools needed:** only Python's standard library (`csv`, `json`, `sqlite3`), all available inside Picard.

## Matching Checked Against the Full Data

Results from `core/chartdb.py` on the full database (milestone 2), shown as the comment details they produce:

| Track tags | Details |
|---|---|
| The Bangles - Walk Like an Egyptian | `1986#1Hot 1987YE#1Hot` |
| Whitney Houston - I Will Always Love You | `1992#1Hot 1992#1R&B/Hip-Hop 1992#1Pop 1993YE#1Hot` |
| Coolio feat. L.V. - Gangsta's Paradise | `1995#1Hot 1995#2R&B/Hip-Hop 1995#17Pop 1995YE#1Hot 1996YE#33Hot` |
| Queen - Bohemian Rhapsody (Remastered 2011) | `1992#2Hot 2018#4Rock 1976YE#18Hot 1992YE#39Hot` |
| Garth Brooks - Friends in Low Places | `1990#1Country` |
| Selena - Amor Prohibido | `1994#1Latin` |
| Taylor Swift - Love Story (Taylor's Version) | `2021#11Hot` (the re-recording's own history) |
| Lil Nas X feat. Billy Ray Cyrus - Old Town Road (Remix) | `2019#1Hot 2019YE#1Hot` (the original's history; the remix didn't chart separately) |
| Los Del Rio - Macarena (Bayside Boys Mix) | `1996#1Hot 1996#5Pop 1996YE#1Hot 1997YE#82Hot` (this mix charted under its own title) |

- **Classic songs on newer charts:** the Rock chart started in 2009, so older rock songs appear there only when they came back, such as "Hotel California" (`2016#6Rock`, after Glenn Frey's death). The year shows it was a later return. This is real Billboard data, and wanted.
- **Remixes:** Billboard lists "Old Town Road" under its plain title, even though the remix with Billy Ray Cyrus drove its success. So a remix is matched as itself first, and if it has no history of its own, the original song's history is used.
- **Fuzzy matching:** among same-artist titles, 101 pairs are close enough to match at the 0.90 threshold. Most are spelling variants of one song ("Reelin' in the Years" and "Reeling in the Years"), which is the intended use. A few are different songs whose titles differ only by a number ("Beat Box 2" and "Beat Box 3"), so titles that both contain numbers must have the same numbers to match.

## Risks

- **Sources can disappear.** The chart data belongs to Billboard, and these archives are third-party compilations. A similar repo, `KoreanThinker/billboard-json`, has been disabled by GitHub staff for a terms-of-service violation; the reason isn't public. Mitigations:
  - The imported local database keeps working if a source goes away.
  - The secondary Hot 100 source covers the same years; the plugin would be updated to use it.
- **Wikipedia pages can change.** A page edit could change a table's layout. The importer checks that each year has 100 ranks and reports the years that don't, instead of importing them silently. Song article rows that can't be read are skipped, or read by Claude when an API key is set.
- **Billboard's terms.** This research didn't review Billboard's terms of use. The plugin downloads public archives for personal use and doesn't contact billboard.com.

## Decisions

Made 2026-11-24:
1. **Genre charts:** included, with data ending in 2018. The README states the limit.
2. **Secondary source:** documented above and not built into the plugin. If the primary Hot 100 source stops working, the plugin will be updated to use the secondary one. No "Import from file" option.
