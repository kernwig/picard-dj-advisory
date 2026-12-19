# Project Plan: DJ Advisory, a Plugin for MusicBrainz Picard 3

DJ Advisory is a Picard plugin that checks each song's lyrics and Billboard chart history, then writes a short code and summary into the Comment tag. It works with any player that shows ID3 comments.

The UI and workflows are designed in `ui-design.md`. These two files are the canonical project plan and design; implementation decisions and milestone status are maintained here.

## Objective

Tag freshly ripped CDs for DJ use with [MusicBrainz Picard 3.0](https://blog.metabrainz.org/2026/10/04/picard-3-0-released/), plus the DJ Advisory plugin.

Picard already handles:
- Full tags (title, artist, album, year, track, genre, album artist, composer, disc number) from MusicBrainz.
- Release lookup by CD disc ID, by tags, or by AcoustID fingerprint.
- Cover art.
- Editing everything before saving.

The plugin adds:
1. **Lyrics** from the file or LRCLIB, shown in a dialog and **never written to files**.
2. **Billboard chart history**: the weekly peak and its year on every chart the track appeared on, plus its rank on each year-end chart it made. A local chart database is supplemented by the song's Wikipedia article.
3. **Language**: cursing (mild) and profanity (strong) words, masked to the first letter plus `**` (`hell` -> `H**`).
4. **Themes** via Claude: alcohol, drugs, sexual content, violence, self-harm, crime, gambling. Optional: without an Anthropic API key, this step is skipped and everything else still works.
5. An **advisory comment** combining all of the above, with a 4-character at-a-glance code.
6. **Genres** from the song's Wikipedia article, added to the genre tag.

The primary user works in a GUI, not a command line.

## Why Picard

Each requirement checked against Picard 3.0 (the source was checked at commits `9ddb25c` and `5905985`):

| Requirement | How Picard covers it |
|---|---|
| MusicBrainz tags, editable | Built in. The metadata view shows original and new values side by side before Save. |
| Freshly ripped CD | Built in: **Tools > Lookup CD** reads the disc ID with the bundled `libdiscid` for an exact release match. It can also read EAC, dBpoweramp, whipper and CyanRip rip logs. |
| Acoustic fingerprints | Built in: **Scan** uses AcoustID with the bundled `fpcalc`. Needs a free AcoustID API key. |
| Cover art | Built in (Cover Art Archive). |
| ID3v2.4, UTF-8 | Picard defaults: `write_id3v23 = False`, `id3v2_encoding = utf-8`. |
| Single COMM frame `lang='eng'`, `desc=''` | Picard's `comment` tag is saved as exactly that frame. |
| Lyrics not in files | The plugin keeps lyrics in its own cache and never sets Picard's `lyrics` tag. |
| Show lyrics and findings | Plugin context-menu action opens a PyQt6 dialog (`api.tagger.window` is the parent). |
| Show the code in Picard's lists | Picard 3 custom columns, defined by the user with a one-line script (see `ui-design.md`). The plugin API can't add columns itself. |
| HTTP to LRCLIB, Wikipedia and Claude | `api.web_service.get_url` / `post_url` support arbitrary URLs, JSON bodies, and custom headers. Picard spaces requests to one host at least a second apart and retries HTTP 429 and 503 replies with backoff. |
| Local Billboard database | `sqlite3` is bundled in Picard's packaged builds specifically for plugins. |
| Settings | `api.register_options_page` adds a page under Options > Plugins. |
| Windows and macOS | Picard ships installers for both. The plugin is pure Python. |

When a file is matched, Picard copies the MusicBrainz values into the file's tags before it calls the plugin's post-addition hook (`Track.add_file`). So lookups use the corrected artist and title.

Discogs and Beatport are not needed.

### Constraints

- **No third-party Python packages.** Picard 3 has no plugin dependency system yet (an open design question in its plugin docs). The plugin can use only the Python standard library, PyQt6, Picard's API, and libraries Picard itself bundles (such as `mutagen`). So:
  - No `anthropic` SDK: call the Messages API over HTTPS with `web_service.post_url`.
  - No `rapidfuzz`: use `difflib` for fuzzy matching, only on a short list of candidates (see Billboard).
- **Main thread.** Plugin callbacks run on Picard's user-interface thread. Slow local work would freeze the window during long runs. Measured in milestone 2: chart matching takes under 2 ms per track, so only the Billboard import (about 2 seconds of parsing) needs to run off the main thread. Found in milestone 3: Picard's background-task helper (`picard.util.thread.run_task`) exists in 3.0.5 but is not part of the plugin API. The plugin uses Qt's own `QThreadPool` instead, which is public and stable, and hands results back to the main thread with a Qt signal. Picard's web service calls stay on the main thread, as Picard requires.
- **Run time.** No additional per-track delay is imposed beyond Picard's scheduling and API rate-limit responses. A full re-analysis of 17 tracks took 58 seconds (about 3.4 seconds per track). Estimates use measured network timings, falling back to 3.5 seconds per network track; cached and local checks start at zero.
- **Claude rate limits.** Anthropic limits requests per minute by account tier. Long runs will get "too many requests" (HTTP 429) responses. The plugin waits for the time the response asks for, then retries, instead of failing the track.
- **API key storage.** `plugin_config` is stored in Picard's config file in the user profile, in plain text. The plugin reads the `ANTHROPIC_API_KEY` environment variable first and only falls back to the options page. The key is never written to the log.
- **New API.** The v3 plugin API shipped in October 2026, so expect small changes between Picard releases. The plugin is built and tested against **Picard 3.0.5**; the README states the tested version.

## Platform and Target

- **Primary OS:** Windows 11. macOS is supported.
- **Computers:**
  - **End user:** Windows 11 with a CD drive, running Picard.
  - **Development and testing:** a Mac with Picard and ripped MP3s, and a second Mac running Mixxx. Most testing happens on the Macs; the Windows PC confirms the CD workflow and the plugin install.
- **Players:** any player that reads the ID3 comment. The plugin itself is not tied to one.
- **Test player: [Mixxx](https://mixxx.org/)**, the user's DJ software, which reads tags with TagLib.
  - Mixxx stores and shows the full comment, but a long comment doesn't fit in the Comment column of the track list. A fixed 4-character code goes first, so the most important findings can be seen at a glance.
  - Mixxx search matches substrings anywhere in the field and cannot match a character at a position. The code is for reading by eye. Search uses the spelled-out details (`#1Hot`, `ALCOHOL`, `Violence`, or a masked word such as `F**`).
  - Because the chart name follows the position, `#1Hot` matches only #1 on the Hot 100 (weekly or year-end), not #10-#19. `YE#` finds every year-end entry.
  - Mixxx treats `*` as a normal character in search. Masked words always contain `**`, so searching `comment:**` lists every track with cursing or profanity. The `comment:` filter keeps censored song titles from matching.
  - Mixxx search ignores case, so searching `alcohol` finds both levels.
  - **Tracks already in the Mixxx library** must be re-read after saving: select them and use **Import Metadata from File Tags**. A library rescan only adds new files. This is normal Mixxx procedure. Other players' procedures are out of scope.
  - Mixxx cannot display lyrics ([issue #7319](https://github.com/mixxxdj/mixxx/issues/7319)).
- **Ripping:** Windows Media Player Legacy, set to MP3 at 320 kbps. The newer Media Player app may not offer ripping. The rip can stay as is because Picard re-tags from MusicBrainz anyway. Switching to EAC or dBpoweramp is optional: they produce rip logs that Picard can use for an exact lookup after the CD is out of the drive.
- **Typical use:** one album right after ripping. One-time backfill of the existing ~13,000-track library.

## Workflows

Both workflows are diagrammed in `ui-design.md`.

- **Fresh CD:** rip, add the folder to Picard, Lookup CD, and match. DJ Advisory analyzes each track as it is matched. Review anything with a `?` or a doubtful finding, then Save. New files are simply added to Mixxx.
- **Backfill (once):** add a few hundred existing files at a time, without matching them to MusicBrainz. Run **DJ Advisory > Analyze**, spot-check, and Save. In Mixxx, select the updated tracks and **Import Metadata from File Tags**. Lookup results are cached, so stopping and resuming is safe.

The Batch API is dropped to keep things simple; the backfill uses the regular Messages API. Using the original plan's estimate of $0.50–1.50 with the Batch API's 50% discount, that comes to a few dollars. Re-check pricing at implementation time. The prompt (instructions and definitions) is sent with every track and may cost more than the lyrics, so consider Anthropic's prompt caching.

## Analysis Steps

Each track goes through these steps. Only the steps that call a web service are cached.

| Step | Source | Cached? | On **Analyze** |
|---|---|---|---|
| Lyrics | Embedded lyrics in the file, then LRCLIB | Yes | Fetched only if not cached |
| Instrumental | Picard's `language` tag, LRCLIB, title, manual flag | Manual flag only | Recomputed |
| Wikipedia | The song's article, read by the parser, or by Claude when the parser can't | Yes | Fetched only if not cached |
| Billboard | Local chart database, merged with the cached Wikipedia data and filtered by genre | No | Recomputed |
| Language | Word lists | No | Recomputed |
| Themes | Claude | Yes | Classified only if not cached and a key is set |
| Comment | All of the above, plus overrides | No | Rebuilt |
| Genre tag | Picard's genres plus the article's infobox genres | No | Rebuilt |

So word-list edits and new Billboard data take effect on the next **Analyze** without any web calls. **Re-analyze** also refetches lyrics (unless entered by hand) and the Wikipedia article, and re-runs Claude.

## Comment Format

```
<code> <details>[ / <existing comment>]
```

### Code (always 4 characters)

| Pos | Meaning | Values |
|---|---|---|
| 1 | Best weekly peak across all Billboard charts | `1`-`9`; `-` if not charted or no peak in the top 9; `?` if no Billboard data is imported and Wikipedia has no entries either. Year-end ranks don't affect it. |
| 2 | Language | `P` profanity, `C` cursing, `-` clean, `?` no lyrics |
| 3 | Substances | See the table below |
| 4 | Mature themes, highest precedence first | `M`/`m` two or more of sex, violence, self-harm; `S`/`s` sex, `V`/`v` violence, `H`/`h` self-harm, `C`/`c` crime, `G`/`g` gambling, `-` none, `?` no lyrics |

Mature theme definitions:
- **Sex** (`S`): sexual activity or innuendo. Romance, flirting, and kissing alone don't count.
- **Violence** (`V`): actual or suggested harm to others, such as fighting, assault, or murder. Merely mentioning military service, soldiers, a tour of duty, veterans, police, or weapons does not count unless the lyric suggests someone is hurt or killed.
- **Self-harm** (`H`): someone deliberately harming or killing themselves, or thoughts or statements of wanting to: suicide, self-injury such as cutting, or wanting to die. Risk, danger, dying from another cause, and idioms about death ("a hill I'll die on", "ride or die", "get me killed") are not self-harm.
- **Crime** (`C`): illegal acts other than violence and drug use, such as theft, robbery, or fraud.
- **Gambling** (`G`): betting, casinos, or card games for money.

Each theme is `implied` (suggested: innuendo, a euphemism, the aftermath) or `explicit` (named or described directly). Position 4 uses lowercase for implied and uppercase for explicit:
- Two or more of sex, violence, and self-harm give `M` if any is explicit, or `m` if all are implied. Exactly one of them uses its own letter and case.
- Crime (`c`/`C`) is used only when none of sex, violence, or self-harm is present. Gambling (`g`/`G`) is used only when none of those and no crime is present.
- Examples: implied violence + explicit self-harm is `M`; implied sex + implied violence is `m`; implied sex + implied violence + explicit crime is `m`; implied self-harm + explicit crime is `h`; explicit crime + implied gambling is `C`.

Position 3 uses lowercase for a passing mention. It uses uppercase when the theme is pervasive, or when both substances appear.

| Lyrics contain | Code |
|---|---|
| Drugs and alcohol (any level) | `D` |
| Pervasive drugs | `D` |
| Passing drug mention only | `d` |
| Pervasive alcohol only | `A` |
| Passing alcohol mention only | `a` |
| Neither | `-` |
| No lyrics | `?` |

- Profanity wins over cursing.
- Position 4 shows the highest-precedence theme present. The details list all of them.
- Instrumental tracks are clean: positions 2-4 are `-`, and the details include `Instrumental`. See "Instrumental detection" below.
- A step that has not run yet shows `?` in its position.
- Without an Anthropic API key, the theme classification is skipped: positions 3 and 4 are `?` and the details have no substance or mature-theme words. Billboard and language still fill positions 1 and 2. Instrumental tracks still get `-` in positions 2-4, because no classification is needed.
- A value set by hand in the review dialog replaces the automatic one, including a `?`.
- Parse regex: `^[1-9?-][-CP?][-aAdD?][-mMsSvVhHcCgG?](?: |$)`

### Details

One space-separated list, in the same order as the code positions. Every item is a single word with no spaces inside it. Empty groups are omitted.
1. **Billboard.** At most two words: the best weekly peak and the best year-end rank. Each is the year, `#`, the position, and the chart name, with no spaces.
   - **Weekly peak:** the entry with the lowest peak across all charts, with the year the peak was first reached: `1987#3Hot`, `1994#7Country`. This includes peaks of #10 and lower.
   - **Year-end rank:** the entry with the lowest rank across all charts and years: the year, `YE`, then the rank: `1987YE#24Hot`. It follows the weekly word.
   - **Ties** go to chart order (`Hot`, Country, R&B/Hip-Hop, Latin, Pop, Rock, Dance/Electronic), then the earlier year.
   - Only entries that pass the genre filter count (see [Wikipedia](#wikipedia-wikipediapy-corewikichartspy-corewikitextpy)). The review dialog lists every entry with its checkbox; unchecking the best one makes the next best appear.
   - **Chart names** come from the fixed short-name table in `research/billboard-data.md`. The Hot 100 is written `Hot`. Other charts drop a leading "Hot" and their spaces, so no other chart name starts with `Hot`: "Hot Country Songs" becomes `Country`. The R&B/Hip-Hop chart is written `R&B`, its name for most of its history; only the comment word differs, and its short name stays `R&B/Hip-Hop` in `charts.db`, the cache, saved overrides (`w:R&B/Hip-Hop`) and the review dialog.
   - Weeks on chart are not in the comment; the review dialog shows them.
2. **Language**: masked profanity words first, then masked cursing words: `F** S** H** D**`. The code's second character says whether profanity is present. `NoLyrics` goes here when lyrics are missing, and `Instrumental` for instrumental tracks.
   - If the language is set to Clean by hand, no words are listed.
3. **Substances**: `drugs`/`DRUGS`, then `alcohol`/`ALCOHOL`.
   - Pervasive: all caps (`DRUGS`, `ALCOHOL`).
   - Passing: all lowercase (`drugs`, `alcohol`).
4. **Mature themes** in precedence order: `sex violence self-harm crime gambling`.
   - Explicit: all caps (`SEX`, `SELF-HARM`, `CRIME`).
   - Implied: all lowercase (`sex`, `self-harm`, `crime`).
5. **`Unchecked`**, last, when a step failed: a lookup or Claude call that errored after its retries. The `?` in the code shows which position is affected. This tells a `?` that another **Analyze** may fix apart from a `?` that is expected: `NoLyrics`, no API key, or no Billboard data imported. Searching `Unchecked` finds these tracks.

Masking: the word's first letter, uppercased, followed by `**` (`fucking` -> `F**`, `hell` -> `H**`). This merges variations of one word into a single entry. It also merges different words with the same first letter (`shit` and `slut` both become `S**`). The review dialog shows the actual words. Entries are deduplicated per track in order of first appearance. If a letter appears in both groups, it is listed once, in the profanity group. Masked words are the only generated text that contains `*`.

### Existing comment

- The existing comment follows the details, separated by ` / ` (a slash with a space on each side).
- **Where it comes from:** the comment currently in Picard's memory for that file, so text typed in Picard but not yet saved is kept. Before the first analysis, that is the comment read from the file.
- Generated details never contain ` / `. Chart names that include a slash keep it unspaced (`Dance/Electronic`), so they never look like the separator.
- **First run** (no code present): the whole existing comment is kept after ` / `, even if it contains slashes. The exception is a known junk comment (next bullet).
- **Junk comments are dropped.** On the first run, an existing comment is dropped when the *whole* comment matches a pattern in the plugin's `data/junk_comments.txt`, such as a store ID (`Amazon.com Song ID: 123456`), a bare URL, or a ripper or encoder stamp. Comments with any other text are kept whole. Each dropped comment is written to Picard's log, and the review dialog shows it.
- **Re-runs** (comment matches the parse regex): replace the code and everything up to the first ` / `. Keep the text after it, trimmed of surrounding spaces, including any slashes it contains. If there is no ` / `, the remainder is generated text and is replaced entirely.
- An empty existing comment produces no ` / `. Empty details produce no extra space: `---- / Warmup opener`.

### Examples

```
3C-- 1987#3Hot 1987YE#24Hot H**
-PDM F** S** D** drugs ALCOHOL SEX violence
7-a- 1994#7Country alcohol / Warmup opener
2--- 1999#2R&B 1999YE#11R&B
1??? 1965#1Hot 1965YE#5Hot NoLyrics
-C?? H**
2??? 1999#2Country Unchecked
5--- 1969#5Hot Instrumental
--Dh DRUGS self-harm
---C CRIME
----
---- / Warmup opener / ends cold
```

## Plugin Components

### Entry point (`__init__.py`)

`enable(api)` registers:
- File, track, album, and cluster actions under a **DJ Advisory** submenu: **Analyze**, **Re-analyze**, **Review...**, and **Mark as Instrumental**.
- Tools-menu actions under **DJ Advisory**: **Import Billboard Data...** and **Open Data Folder**.
- `register_file_post_addition_to_track_processor`: auto-analyze when a file is matched. It can be turned off in options.
- `register_options_page`: settings.

### Job queue (`core/jobs.py`, with a Qt driver in milestone 4)

- One queue for all runs, whether started automatically or from a menu. A track already queued is not added twice.
- Picard reports matches one file at a time. Files matched within a short window (about 2 seconds) are grouped into one run, so the track-count rules in `ui-design.md` apply to automatic runs too.
- Tracks open in the review dialog are held until it closes.
- Saving while a run is in progress is allowed. Tracks finished after the save show as modified in Picard again and need another Save.

### Cache (`core/cache.py`)

- SQLite file `cache.db` in the plugin's data folder: `dj-advisory` inside Picard's own data folder (`QStandardPaths.AppDataLocation`, next to Picard's `plugins3` folder). The plugin directory is read-only to Picard, so nothing is written there.
- Tables: lyrics (including "not found", "instrumental", and lyrics entered by hand), themes, Wikipedia results (article title, chart data and genres; "no article" too), overrides (from the review dialog, including Billboard exclusions and the manual instrumental flag), and run timings for time estimates.
- **Version:** `SCHEMA_VERSION` in `core/cache.py`. A cache written under another version, or with none, is deleted whole when it opens and rebuilt empty; nothing is migrated. Bump it with any incompatible change: a change to the tables, or to what a cached row means, such as a Wikipedia parser change that would read cached pages differently. Version 3 (December 2026) added expiry and the original-version rule; version 4 keeps a table's year range on weekly Wikipedia entries; version 5 narrows the themes prompt's self-harm definition, so cached themes are classified again. Caches from earlier versions are cleared. A change to a Claude prompt that would classify cached tracks differently counts as incompatible.
- **Expiry: 30 days for everything** (`MAX_AGE_DAYS`). The plugin usually sees a track once, so a cache hit on anything more than a day old is unusual; the cache only has to last through a backfill session and a later review. Each time the cache opens, lyrics (hand-entered too), themes, Wikipedia results and overrides older than 30 days are deleted, each by the time it was written, and then the tracks left with nothing.
- **Re-analyze** refreshes the selected tracks (all but hand-entered lyrics and overrides); deleting `cache.db` resets everything.
- **Keys:** the MusicBrainz recording ID when known, otherwise normalized artist + title + duration. On lookup, durations within 2 seconds count as the same track (rounding would split durations that straddle a boundary, such as 180.9 and 181.1 seconds). When a file gains a recording ID (it gets matched), its fallback entry is reused if there is no entry for that recording ID, so hand-entered lyrics and overrides are kept. An existing recording-ID entry remains authoritative.

### Lyrics (`lyrics.py`)

1. **Embedded lyrics** already in the file (Picard's `lyrics` tag) are used first. This is rare. They are left in the file untouched.
2. **LRCLIB `GET /api/get`** by artist, title, album, and duration via `web_service.get_url`. This needs the duration within about 2 seconds and close names.
3. **LRCLIB `GET /api/search`** by artist and title when the exact lookup finds nothing. Pick the best result by name similarity and duration.
- Requests send an identifying User-Agent (plugin name, version, and repo URL), as LRCLIB asks.
- A request with no reply (timeout, lost connection) or with HTTP 500, 502 or 504 is retried twice, after 3 and then 6 seconds, as for Wikipedia (`core/network.py`). Picard retries 429 and 503 itself.
- Results are cached, including "not found" and "instrumental".
- Existing Picard 3 LRCLIB plugins, such as [picard-sozler](https://github.com/protodeniz/picard-sozler), are useful references. They write lyrics into files, so we don't use them directly.

### Instrumental detection (`lyrics.py`)

A track is instrumental if any of these sources says so. A manual setting in the review dialog overrides all of them.
1. **MusicBrainz, through Picard.** Picard sets the `language` tag to `zxx` ("no lyrics") when the MusicBrainz work's language is `zxx` or the recording's performance relationship has the `instrumental` attribute. This needs Picard's **Use track relationships** option (Options > Metadata), which is off by default. Already-tagged files in the backfill may carry the same `zxx` value in their existing language tag.
2. **LRCLIB:** its `instrumental` flag.
3. **Title:** `Instrumental` as a whole word, e.g. `Song (Instrumental)` or `Song - Instrumental Version`.
4. **Manual:** a **Mark as Instrumental** action and a checkbox in the review dialog, saved in the cache.

When none of these apply and no lyrics are found, the track stays `?`. Coverage is incomplete: MusicBrainz and LRCLIB only know what contributors have entered. Detecting vocals in the audio itself would need machine-learning libraries that a Picard plugin can't install, so it is out of scope.

### Billboard (`billboard.py`, `core/chartdb.py`)

- Data sources were chosen in **Phase 0**; findings, coverage, and the chart short-name table are in `research/billboard-data.md`:
  - Weekly Hot 100 from `utdata/rwd-billboard-data`, 1958 to now.
  - Year-end Hot 100 from Wikipedia's yearly list pages, 1959-2025, gaining a year each December.
  - Six weekly genre charts (Country, R&B/Hip-Hop, Latin, Pop, Rock, Dance/Electronic) from `pdp2600/chartscraper`. That data ends at 2018-12-31.
  - Later genre peaks and year-end genre ranks come from each song's own Wikipedia article (see [Wikipedia](#wikipedia-wikipediapy-corewikichartspy-corewikitextpy)), where the article lists them. The review dialog notes the 2018 limit for a song from 2019 on that has no Wikipedia entries.
- The plugin uses one source per chart. A secondary Hot 100 source is documented in the research; switching to it means a plugin update.
- **Import Billboard Data** (Tools menu or options page) downloads the chosen datasets and builds a local SQLite database in the data folder. That keeps large data files out of the plugin repo.
- **Year-end Hot 100 import:** the pages `Billboard Year-End Hot 100 singles of <year>` are read as wikitext through the MediaWiki Action API, up to 50 pages per request (the API's limit), so 1959-2025 takes two requests. The rows go through the shared wikitext table reader (`core/wikitext.py`, `chartdb.parse_year_end_wikitext`). Each year is checked before it's saved (about 100 rows, ranks in order); a year that fails is listed as missing.
- Per chart, store the weekly peak position, the date the peak was first reached, total weeks on chart, and every year-end rank with its year.
- **Matching**, kept fast so it doesn't freeze Picard:
  1. Normalize artist and title: lowercase; strip `(feat. ...)`, remaster and radio-edit suffixes, and punctuation. Keep markers of a different version, such as `(Live)`, `(Acoustic)`, `(Instrumental)`, `(Remix)`, or `(Taylor's Version)`, so those versions are matched as themselves first. A re-recording with an unchanged title can't be told apart and will still match.
     - **Remixes fall back to the original.** A remix (a title marked "Remix", "Mix", "Dub", or "Extended") is matched as itself first, so a remix that charted on its own, such as "Macarena (Bayside Boys Mix)", keeps its own history. If the remix has no chart history, the original song's history is used. Live, acoustic, instrumental, and re-recorded versions don't fall back.
  2. Split artist credits on `&`, `and`, `,`, `feat.`, `featuring`, `x`, and `with`, so "A & B" matches "A featuring B".
  3. Look up exact normalized matches in an indexed table.
  4. Only if none is found, fuzzy-match with `difflib` among entries that share the first artist's normalized name, with a conservative threshold.
- Match each track against all charts, then merge Wikipedia's entries and apply the genre filter (next section).

### Wikipedia (`wikipedia.py`, `core/wikicharts.py`, `core/wikitext.py`)

Every analyzed track is looked up on English Wikipedia, whether or not the local chart database matched it, when the option **Look up songs on Wikipedia (charts and genre)** is on (the default). A local match can still lack post-2018 genre peaks, year-end genre ranks, or a genre. The article supplies Billboard placements, year-end ranks, and the song's genres. Pages are read as wikitext through the MediaWiki Action API (`https://en.wikipedia.org/w/api.php`); no rendered HTML is scraped anywhere.

**Requests** (at most two per uncached track, one after the other, with `format=json&formatversion=2&maxlag=5` and the plugin's User-Agent):
1. Search with short descriptions: `action=query&generator=search&gsrsearch="<song name>" <artist> song&gsrlimit=10&prop=description&redirects=1`. Ten results cost little more than five, and a cover's own article (such as "I Will Always Love You (Whitney Houston recording)") can rank below the original's. The song name is the track title without trailing parts in parentheses, brackets or after a spaced dash (`Shake It Off (Taylor's Version)` → `Shake It Off`, `Despacito - Remix` → `Despacito`); a leading part is kept (`(I Can't Get No) Satisfaction`). Page titles may match either the track title or the song name.
2. Page source: `action=query&pageids=<id>[|<id>|<id>]&prop=revisions&rvprop=content&rvslots=main`.

MediaWiki reports database lag (`maxlag`) inside an HTTP 200 reply, which Picard doesn't retry, so the plugin waits and retries it up to three times. A request with no reply at all (it timed out after Picard's network transfer timeout, 30 seconds by default, or lost its connection) or with HTTP 500, 502 or 504 is retried twice, after 3 and then 6 seconds (`core/network.py`); Picard has already retried 429 and 503 itself. Any other failure, or one that lasts, is logged and isn't cached; the track still completes with its local results, and the next **Analyze** tries again.

**Finding the article:**
- A result's title must match the track title by the chart database's fuzzy title rule, with or without a trailing `(… song)`, `(… recording)` or `(… single)`: `High Road (Zach Bryan song)` matches "High Road". Version markers such as `(Taylor's Version)` stay part of the title.
- A result whose short description says song or single **by** the track's artist (`2024 single by Zach Bryan`) is fetched on its own. Otherwise up to three title-matching results are fetched in the one page request, and their infoboxes decide. Standards often have descriptions that name no artist ("Misty": "1954 instrumental with lyrics added in 1959").
- A wrong article is worse than none. Without a page that has exactly one version by the track's artist, the track records "no article", or Claude reads the page (below).

**Songs with several versions.** Some articles cover several recordings, each with its own infobox, genre and charts. [Misty](https://en.wikipedia.org/wiki/Misty_(song)) has a Johnny Mathis infobox in the lead and a Ray Stevens infobox in `==Ray Stevens version==`.
- Each infobox (`{{Infobox song}}`, `{{Infobox single}}`) starts a version. A version covers the section its infobox sits in, with its sub-sections. An infobox in the lead covers everything not covered by another version, except sections under a heading about another artist's recording (a heading with "version", "cover", "remix" or "rendition" that doesn't name the version's artist).
- Only the version whose infobox artist matches the track's artist is used (the chart database's fuzzy artist rule), with only its own genres and chart tables. If none matches, the parser doesn't guess.
- **Several versions by the track's artist** (a remix, a re-recording such as "Taylor's Version"): the track title decides. A version's markers are the words remix, version, re-record(ed/ing), live, acoustic or demo in the heading that holds its infobox, or in the trailing part of its infobox `name`; a heading or name saying "original" has none, and words of the song name itself don't count ("Live Forever"). A title without markers ("Despacito", "Despacito (feat. Daddy Yankee)", "Jolene (2009 Remaster)") takes the original: the one version without markers. A title with markers ("Shake It Off (Taylor's Version)") takes the one version that has the same markers. If that leaves no single version (two unmarked versions, or a "(Live)" title with no live version), the parser doesn't guess.
- A `{{single chart}}` row whose `artist=` names someone else is skipped.
- Results: the Johnny Mathis track gets `1959#10R&B` (its table says `Chart (1959–1960)`, and without a US Hot 100 year to go by, both entries show `~1959`); the Ray Stevens track gets `1975#3Country 1975YE#91Hot`.

**Reading the charts:**
- Chart sections are any heading containing "chart" (`Charts`, `Weekly charts`, `Chart performance`), except decade-end, all-time, certification, sales and release-history sections.
- A table is **year-end** if its heading says "year-end", or, when the heading says neither weekly nor year-end, if its header has a `Year-end`, `Position` or `Rank` column. Every other chart table is weekly.
- Rows are `{{single chart|<ID>|<position>|…}}` (also spelled `{{singlechart}}`), `{{Year-end single chart|<ID>|<rank>|year=…}}`, or hand-written rows whose label starts with `US` and names a known Billboard chart (`US Hot Country Songs (''Billboard'')`, `US Hot Latin Songs`). A label naming another publisher is skipped even when the chart name matches. Other countries, Billboard's non-US charts, and US charts by other publishers (Cash Box, Dance Music Report) are skipped. Unknown US Billboard charts are skipped and logged.
- The year comes from the table header (`Chart (2024)`), or from a column holding only a year. A range (`Chart (1981–1983)`) is kept with each weekly entry, which is marked approximate (`~`). The header covers every country in the table, so its first year is often a non-US release year (Down Under charted in Australia in 1981 and in the US in 1983). The year shown is chosen during the merge, inside the range, from the song's best-known US year: the local weekly Hot 100 peak (exact dates), else the best local year-end Hot 100 rank, else the best year-end Hot 100 rank in the article; with none of these inside the range, the first year. Africa (`Chart (1982–1983)`) and Down Under both get `~1983`. Claude reports a range as `year` and `year_to`. Weeks on chart are unknown.
- A dash or empty position means "didn't chart". When two rows map to the same short name, the better position wins.

**Chart mapping.** `{{single chart}}` IDs, checked against Wikipedia's `Module:Music chart/single.json` in December 2026:

| Template ID | Short name |
|---|---|
| `Billboardhot100` | `Hot` |
| `Billboardcountrysongs`, `Billboardcountryairplay` | `Country` |
| `Billboardrandbhiphop`, `Billboardrandbsongs`, `Billboardrandbhiphopairplay`, `Billboardrapsongs`, `Billboardrhythmic` | `R&B/Hip-Hop` |
| `Billboardlatinsongs`, `Billboardlatinairplay` | `Latin` |
| `Billboardpopsongs`, `Billboardadultpopsongs`, `Billboardadultcontemporary` | `Pop` |
| `Billboardrocksongs`, `Billboardrockairplay`, `Billboardalternativesongs`, `Billboardhotalternativesongs`, `Billboardmainstreamrock` | `Rock` |
| `Billboarddanceelectronic`, `Billboarddanceclubplay` | `Dance/Electronic` |

`{{Year-end single chart}}` IDs (`Module:Music chart/year-end-single.json`): `US` → `Hot`; Adult Contemporary, Adult Pop Airplay → `Pop`; Hot R&B Songs, Hot Rap Songs, Rhythmic → `R&B/Hip-Hop`; Hot Latin Songs, Latin Airplay → `Latin`; Dance Electronic → `Dance/Electronic`.

Hand-written labels, after removing the leading `US`, the word `Billboard`, italics, footnotes and anything in parentheses:

| Wikipedia chart name | Short name | Kind |
|---|---|---|
| Hot 100 | `Hot` | exact |
| Hot Country Songs, Country Songs, Hot Country Singles, Hot Country Singles & Tracks | `Country` | exact / former name |
| Country Airplay | `Country` | close |
| Hot R&B/Hip-Hop Songs, Hot R&B Singles, Hot R&B Sides, Hot Black Singles, Hot Soul Singles, Hot R&B/Hip-Hop Singles & Tracks | `R&B/Hip-Hop` | exact / former name |
| Hot Rap Songs, Hot Rap Singles, R&B/Hip-Hop Airplay, Rhythmic, Rhythmic Top 40 | `R&B/Hip-Hop` | close |
| Hot Latin Songs, Hot Latin Tracks | `Latin` | exact / former name |
| Latin Airplay | `Latin` | close |
| Pop Airplay, Pop Songs, Mainstream Top 40 | `Pop` | exact / former name |
| Adult Pop Airplay, Adult Top 40, Adult Contemporary, Hot Adult Contemporary Tracks, Easy Listening | `Pop` | close (Easy Listening is Adult Contemporary's former name) |
| Hot Rock & Alternative Songs, Hot Rock Songs | `Rock` | exact / former name |
| Hot Alternative Songs, Alternative Airplay, Alternative Songs, Modern Rock Tracks, Mainstream Rock, Mainstream Rock Tracks, Album Rock Tracks, Rock Airplay | `Rock` | close |
| Hot Dance/Electronic Songs | `Dance/Electronic` | exact |
| Dance Club Songs, Hot Dance Club Play, Hot Dance Music/Club Play, Dance Club Play | `Dance/Electronic` | close |

The original chart name is shown in the review dialog's tooltip.

**Merging with the local database:**
- The local database wins for any chart it covers: the same chart for weekly entries, the same chart and year for year-end entries. Wikipedia adds every chart and year-end year the local match lacks.
- The weekly Hot 100 is complete locally, so Wikipedia's is used only when the local database has no match for the song (or no data is imported).
- Wikipedia entries get IDs such as `wiki:w:Country` and the same override keys as local ones (`w:<chart>`, `y:<chart>:<year>`), so unchecking works the same way.

**Genre filter.** The song's genres are the article's infobox genres plus the file's `genre` tag. Genre charts that match none of them are dropped, for local and Wikipedia entries alike; `Hot` is always kept, and with no known genres nothing is dropped. A song with several genres keeps every matching chart.

| Genre keywords | Chart |
|---|---|
| country | `Country` |
| r&b, rhythm and blues, soul, hip hop, rap, funk | `R&B/Hip-Hop` |
| latin, reggaeton | `Latin` |
| pop | `Pop` |
| rock, alternative, grunge, punk, metal | `Rock` |
| dance, electronic, house, techno, disco, edm | `Dance/Electronic` |

Examples: "Country pop" keeps `Country` and `Pop`; "Hip hop, R&B" keeps `R&B/Hip-Hop`; "House, Dance-pop" keeps `Dance/Electronic` and `Pop`.

**Claude fallback.** The parser handles the common layouts quickly, for free and the same way every time. Claude reads a page only when all of these hold: the option is on, an API key is set (and wasn't rejected this session), the page title matches, and the parser can't give a trustworthy answer:
- no version, or more than one, matches the track's artist; or
- the chosen version has US Billboard rows the parser couldn't read (no position or no year); or
- the chosen version has no chart table, but its text gives a Billboard position ("peaked at No. 14 on the Billboard Hot 100").

Unknown Billboard charts are not a reason to ask. Claude is sent the track's artist, title, album year and genre tag, plus an excerpt: every infobox, every chart section as wikitext, and the sentences that mention Billboard or a chart position (a few thousand tokens). The request uses the theme check's key, model, structured output, rate-limit waits and deadlines (`core/wikicharts.claude_request_body`, sent by `themes.py`). Its JSON answer gives the version's artist, whether it matches the track, its genres, and its weekly and year-end placements with chart names as the page writes them. The answer is checked:
- `matches_track` false, or an artist that doesn't match, means "no article" (or the parser's own result, when it found the version).
- Chart names go through the same mapping and the same rule as table rows: a known Billboard chart name counts with or without the word Billboard (`US Hot Latin Songs`), and a name with another publisher (`Cash Box`) is dropped. The prompt tells Claude the same. Claude never picks the short name.
- Every position and year must appear in the excerpt; an entry whose numbers don't is dropped.
- The parser's own entries win over Claude's for the same chart.

A Claude error leaves the parser's result, cached with a flag so the next **Analyze** asks again. Without a key, the parser's result is used on its own. Entries read by Claude are marked in the review dialog's tooltip.

**Genre tag.** When exactly one version's infobox artist matches the track's artist, that infobox's genres are combined with Picard's existing `genre` values and set on the file and its track (written on Save). This is separate from charts: it applies whether or not the song charted, and chart filtering, unchecked entries and Claude's answers don't affect it.
- Picard's values come first, in their order and spelling; each infobox genre is appended if not already present. Values are trimmed and compared ignoring case, keeping the first spelling (`country` and `Country` are one genre; `Country` and `Country pop` are two). The placeholder `unavailable` (any case) is dropped, from Picard's values too.
- It runs on every analysis, cached tracks included, so a re-match that resets the genres to MusicBrainz's values gets them back. Running it again adds nothing.
- With no article, no infobox genres, or no single matching version, the tag is left alone.

**Speed and caching:**
- A result is cached per track (the `wiki` table), including "no article", for 30 days like the rest of the cache. A parser change that would read cached pages differently bumps the cache's `SCHEMA_VERSION`, which clears the cache, so the next **Analyze** reads every page again. The row stays with the track when it gains a recording ID. **Re-analyze** looks the article up again; turning the option off skips the lookup and the merge.
- A track without a cached result counts as network work for the progress window, the "more than 22 uncached tracks" confirmation, and time estimates. Each uncached track adds about 1-3 seconds.

**Risks:**
- Wrong article or version: strict title and artist checks, version splitting, the `artist=` row check, refusing to guess, the `W` mark in the dialog, and uncheck-to-drop.
- Several versions by one artist (a remix, a re-recording) are common for hits such as "Despacito" and "Shake It Off". The title rule picks the original unless the title names the version; a remix whose charts sit in the original's tables gets no Wikipedia entries of its own.
- Claude misreading a number: numbers must appear in the excerpt, names go through the mapping, and entries are marked.
- Close-chart mapping counts an airplay peak as the main genre chart in the comment (Adult Contemporary as `Pop`); the review dialog shows the chart's own name, with the short name in the tooltip. A narrow or missing infobox genre can drop a real placement; the file's `genre` tag also counts.
- The genre tag can grow with Wikipedia's genres and spellings; only case and space duplicates are removed, and Picard's "max genres" setting doesn't limit the added values.
- Wikitext varies; unreadable rows are skipped rather than guessed. Tests use saved real pages (High Road, She Drives Me Crazy, Misty) and the 2024 and 1975 year-end lists.

### Language (`core/language.py`, `core/wordlists.py`)

- Two default word lists ship with the plugin: `cursing_words.txt` (mild: hell, damn, crap) and `profanity_words.txt` (strong: the f-word, the s-word).
- The defaults are used, and updated with the plugin, until the user edits a list. **Edit** in the options page first copies that list to the data folder, with a warning that the user's copy will no longer receive updates to the default list. From then on, the user's copy overrides the default. **Restore default** deletes the user's copy.
- Word-boundary regex matching, case-insensitive. Inflections (`-ing`, `-ed`, `-s`) and compounds (`bullshit`, `goddamn`) are listed explicitly in the files.

### Themes (`themes.py`)

- **Optional.** The step runs only when an API key is set (the `ANTHROPIC_API_KEY` environment variable or the options page). Without one it is skipped without an error, and positions 3-4 stay `?`. The step counts as not run, so **Analyze** fills in the themes once a key is added.
- `POST https://api.anthropic.com/v1/messages` via `web_service.post_url` with `x-api-key` and `anthropic-version` headers.
- Use Claude's structured output (a JSON schema or a tool definition) so the answer can't come back as malformed JSON:
  - `alcohol`, `drugs`: `none`, `passing`, or `pervasive`
  - `sexual`, `violence`, `self_harm`, `crime`, `gambling`: `none`, `implied`, or `explicit`
  - Up to three exact lyric quotes for each category, listed before its level.
- The prompt defines "passing" (a brief mention or single reference) vs. "pervasive" (a recurring or central theme), with examples.
- Each category returns `quotes` first, then `level`. For mature themes, `level` is `none`, `implied`, or `explicit`; implied includes suggestion, innuendo, aftermath, or a non-graphic reference, while explicit means a graphic or direct description.
- The prompt uses the mature theme definitions from the Comment Format section. In particular, violence is harm to others and self-harm is harm to oneself. A song can have both, such as a murder-suicide. Romance, flirting, kissing, or attraction alone is `none` for sex.
- Prompt examples:

  | Theme | Implied | Explicit |
  |---|---|---|
  | Sex | “take me to your bedroom and lock the door” | “jacking off” |
  | Violence | “he won't be coming home tonight” | “I put two in his chest” |
  | Self-harm | “I just want to disappear for good” | “razor on my wrist again” |
  | Crime | “we hit a lick last night” | “we robbed the store at gunpoint” |
  | Gambling | “letting it ride on red” | “lost the rent money at the casino” |
- Mature-theme overrides are stored separately per theme (`theme_sex`, `theme_violence`, `theme_self_harm`, `theme_crime`, `theme_gambling`); setting a theme to `none` removes it from the generated comment. Reset to automatic clears the overrides. Old boolean-valued theme cache entries are not converted; delete the cache after upgrading from that format.
- On HTTP 429 or 529 (overloaded), wait for the `retry-after` time (or back off, doubling up to a minute) and retry. Other errors are retried once, then the track is marked incomplete.
- Picard's network timeout (30 seconds by default) applies to Claude calls too.
- The model ID is a setting, prefilled with Claude Haiku 5.5 (`claude-haiku-5-5`); a blank setting falls back to it. Confirm pricing, structured-output support, and supported parameters when implementing.

### Comment (`core/comment.py`)

- Pure functions to build the comment and to split an existing one into code, details, and existing text. No Picard imports, so they are unit-testable outside Picard.
- Sets the file's `comment` in Picard's memory and refreshes the item, so Picard shows the change in the metadata view and writes it on Save. Milestone 1's matched and unmatched list, Advisory-column, and tag-save checks are complete.
- Removes other comments with an empty description in other languages, so only the `eng` frame remains. Comments with a description (such as iTunes' `iTunNORM`) are left alone. Confirm Picard's tag names for these during implementation.

### UI (`ui/`)

Designed in `ui-design.md`:
- `review_dialog.py`: lyrics with highlighted words, findings with overrides and evidence, Billboard matches, your note, and a live comment preview.
- `analysis_window.py`: progress, cancel, and a summary for runs of more than 1 track; confirmation is shown before runs of more than 22 uncached tracks.
- `progress_window.py`: progress for Billboard data imports.
- `core/progress.py`: run statistics, time estimates, confirmation copy, and summaries.

### Options page (`options_page.py`)

- Anthropic API key (the `ANTHROPIC_API_KEY` environment variable takes priority), model ID with a connection test, word-list editing, Billboard import status and button, the auto-analyze, title-instrumental and Wikipedia toggles, and the data folder.

## Picard Settings

The step-by-step setup, with each setting's options page and label as they appear in Picard 3.0.5, is in the README's **Picard Setup** section. In short: keep the tag defaults (ID3v2.4, UTF-8, ID3v1 also written, existing tags not cleared, no renaming or moving), and turn on **Use track relationships** and **Use genres from MusicBrainz**, which are off by default. Also add an AcoustID key and the Advisory custom column.

## Safety

- Nothing is written until Save. Picard shows old and new values for review first, and **Use Original Value** in the metadata view reverts a change before saving. After Save there is no undo.
- The plugin changes two tags in Picard's memory: the comment, and the genre tag when a Wikipedia article supplies genres.
- Saving rewrites the file's whole tag, not just the comment: Picard saves ID3v2.4, writes ID3v1 by default, and updates the file's modified date ("Preserve timestamps" is off by default). Other tags keep their values. Milestone 1's before-and-after tag comparison is complete.
- The backfill never matches files to MusicBrainz, so tag values other than the comment and genre stay the same.
- Back up the music library before the backfill. The plugin has no backup or restore feature.

## Project Structure

```text
picard-dj-advisory/             # the plugin; a git repo, since Picard 3 installs plugins from git
├── README.md                   # what it is, data limits, setup; points to docs/
├── LICENSE                     # GPL-3.0
├── docs/
│   ├── plan.md
│   ├── ui-design.md
│   └── research/
│       └── billboard-data.md   # Phase 0 findings
├── MANIFEST.toml
├── __init__.py                 # Picard entry point: menus, hooks, options page
├── settings.py                 # option names, defaults, API key lookup
├── paths.py                    # data folder and file locations
├── options_page.py
├── analyzer.py                 # runs Analyze in Picard: the queue driver, applying the comment
├── lyrics.py                   # LRCLIB lookups through Picard's web service
├── billboard.py                # downloads chart data through Picard, then calls core/
├── wikipedia.py                # Wikipedia song lookups (and the Claude fallback) through Picard's web service
├── themes.py                   # Claude calls through Picard's web service
├── core/                       # no Picard or Qt imports; runs and tests outside Picard
│   ├── analysis.py             # findings, overrides, and status for one track
│   ├── lrclib.py               # LRCLIB request parameters and search-result choice
│   ├── network.py              # which failed web requests to retry, and how long to wait
│   ├── themes.py               # Claude prompt, request body, and reading the answer
│   ├── normalize.py            # artist and title normalization shared by matching
│   ├── comment.py              # build and parse the comment
│   ├── language.py             # word detection and masking
│   ├── wordlists.py            # default word lists and the user's edited copies
│   ├── chartdb.py              # parse chart data, build the SQLite chart database, match tracks
│   ├── wikitext.py             # MediaWiki API URLs and responses, wikitext sections, tables, templates
│   ├── wikicharts.py           # song articles: versions, chart rows, genre filter, merge, Claude fallback checks
│   ├── cache.py                # lyrics, themes, Wikipedia results, overrides, and timings in SQLite
│   ├── jobs.py                 # the analysis queue: grouping, holds, thresholds
│   └── progress.py             # run statistics, estimates, confirmations, summaries
├── ui/
│   ├── review_dialog.py
│   ├── analysis_window.py
│   └── progress_window.py
├── data/
│   ├── cursing_words.txt       # defaults; user edits go to the data folder
│   ├── profanity_words.txt
│   └── junk_comments.txt       # patterns for existing comments to drop
└── tests/                      # tests; run with: QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests
    └── fixtures/wikipedia/     # saved real Action API responses
```

`core/` is a separate package so its modules and tests never load Picard. Picard 3 needs Python 3.10 or later, so all code sticks to Python 3.10 features. `tests/pytest.ini` makes `tests/` the pytest root, so pytest never imports the plugin's root `__init__.py`.

## Milestones

0. **Phase 0, Billboard data research: done.** Findings are in `research/billboard-data.md`. Decisions: use the weekly Hot 100, the year-end Hot 100, and the six genre charts whose data ends in 2018. The secondary Hot 100 source is documented there; if the primary source stops working, the plugin will be updated to use it.
1. **Environment checks: done.** The user confirmed the Picard tag-save comparison, Advisory column and filter checks, Mixxx metadata-import checks, and Windows install/workflow checks are complete.
2. **Pure logic: done.** `core/` has comment building and parsing, word detection, normalization, and the chart database (parsers, builder, matching), with tests. The examples in this plan's Comment Format section are reproduced exactly by a test. Matching was checked against the full chart data; results are in `research/billboard-data.md`.
3. **Plugin skeleton: done.** `MANIFEST.toml`, `__init__.py`, `settings.py`, `paths.py`, `options_page.py`, and in `core/` the cache, job queue, and word-list copies, with tests. Loading through Picard 3.0.5's own plugin loader and building the options page were checked offscreen. At the end of this milestone its menu showed only **Tools > DJ Advisory > Open Data Folder**. Background work uses Qt's `QThreadPool` (see Constraints).
4. **Comment pipeline in Picard: done.** `lyrics.py` (LRCLIB `/api/get`, then `/api/search`, with its own deadline because Picard drops timed-out requests without calling back), `analyzer.py` (the Qt driver for the job queue; sets the comment on the file and its track), `core/analysis.py` (findings, overrides, status), `core/lrclib.py` (request parameters and choosing a search result), the four context-menu actions, and `ui/review_dialog.py`. Checked offscreen through Picard 3.0.5's plugin loader against the real LRCLIB API and the real chart data. Billboard matching already runs during Analyze when `charts.db` exists. Re-classifying themes after lyrics are edited remains (milestone 5).
5. **Themes: done.** `themes.py` and `core/themes.py`. Checked against Anthropic's docs in November 2026: Claude Haiku 5.5 costs $0.10 / $0.50 per million input / output tokens (prompts under 100,000 tokens), cache reads $0.01; it takes no `temperature`, defaults to adaptive thinking at medium effort, and caches prompts of 512 tokens or more. The request uses structured output (`output_config.format` with a JSON schema), `output_config.effort: "low"`, and prompt caching on the system prompt (about 850 tokens). Enum values are compared ignoring case, as the docs advise. Waits and retries follow the Themes section; after Claude rejects the API key, the rest of the session's tracks skip the call. The review dialog shows Claude's evidence, editing lyrics re-classifies the track, and the options page has **Test connection**. Checked offscreen with scripted Claude replies (success, 429, 529, 500, a dropped request, 401); the real API was only checked for its 401 reply, because no key was available.
6. **Billboard in Picard: done.** The Tools action and options-page button share a non-modal progress window. Downloads run sequentially through Picard's web service with per-request deadlines; year-end requests are spaced two seconds apart. A worker builds a temporary SQLite database, then the analyzer's connection is closed and the database is atomically replaced on the main thread. Incomplete year-end pages are skipped and reported, and cancellation or a failed required download leaves existing data untouched. `Analyzer.charts()` reopens the database on the next Analyze.
7. **Auto-analyze on match: implementation done.** The post-addition hook submits each newly matched file when the option is enabled. Automatic matches are grouped into one run, already queued tracks are skipped, and cache fallback entries preserve hand-entered lyrics and overrides when a recording ID is added. Picard end-to-end verification remains.
8. **Backfill and run progress: implementation done.** Runs of more than one track show progress, current track, counts, time remaining, rate-limit waits, and a final summary; runs with more than 22 uncached tracks require confirmation. This applies to automatic and manual runs. Unmatched files use the cache's artist/title/duration fallback key and work in batches; add a few hundred at a time as described in `ui-design.md`. Picard end-to-end verification remains.

9. **Wikipedia chart lookup: implementation done.** `wikipedia.py`, `core/wikitext.py` and `core/wikicharts.py`, as described under Wikipedia: song articles supplement the chart database with later genre peaks, year-end genre ranks and genres; songs with several versions; the Claude fallback; the genre filter and genre tag; one weekly and one year-end word in the comment, with `R&B` for the R&B/Hip-Hop chart; the year-end Hot 100 import moved to Action API wikitext, two requests instead of 67. Tests use saved real API responses and a fake web service. The request code was also run against the live API in December 2026 for 17 songs: 15 gave their articles' US Billboard rows, and "Despacito" and "Shake It Off" gave "no article" without a key (each has a second infobox by the same artist). On 2026-12-18 the original-version title rule fixed both, also for "Shake It Off (Taylor's Version)" (`2023#28Hot`), and hand-written `US Hot Latin Songs` rows (no "Billboard" in the label) are read. Picard end-to-end verification remains: analyze songs such as High Road and Misty (check the comment, genre tag, and the review dialog's `W`, `~` and link), run Import Billboard Data (2 year-end requests, about 67 years), check Re-analyze fetches the article again and turning the option off skips it, and re-measure the 3.5-second default per-track estimate now that the Wikipedia step is added.

Theme levels (implied/explicit) and the compact review layout are specified in the Comment Format, Themes, and UI sections above; there is no separate theme-level plan.

## Decisions

- **Platform:** Picard 3 plus a plugin. No standalone app. Discogs and Beatport are not used.
- **Name:** DJ Advisory (`picard-dj-advisory`). Not tied to any one player.
- **Cursing vs. profanity:** mild words are cursing and strong words are profanity. Both lists are editable; edits are a copy in the data folder.
- **Billboard charts:** the weekly Hot 100 (1958 to now), the year-end Hot 100 (1959 on), and six weekly genre charts whose open data ends in 2018. Sources and limits are in `research/billboard-data.md`.
- **Wikipedia (December 2026):** every analyzed song is looked up, not only when the local data is empty; the local database wins for any chart it covers. Genre charts that don't match the song's genres are dropped (the Hot 100 is always kept; nothing is dropped without known genres). Close Billboard charts map to the nearest short name, and Easy Listening maps to `Pop`. Multi-year tables keep their range, and the year shown is the song's US Hot 100 year when it falls inside the range, else the first year, shown with `~`. The review dialog names a Wikipedia entry's chart as Wikipedia does. Year-end genre ranks come from song articles only, not bulk list pages. Pages with several versions use only the track artist's version, and among several by that artist, the original unless the track title names another (a remix or "Taylor's Version"); Claude reads a page only when the parser can't, and its numbers must appear in the page text. The year-end Hot 100 import uses Action API wikitext, with no HTML reader kept as a fallback.
- **Billboard digit:** best weekly peak across all charts. Year-end ranks appear only in the details.
- **Billboard details:** one weekly word, `<year>#<peak><chart>` for the best peak, and one year-end word, `<year>YE#<rank><chart>` for the best rank; ties go to chart order, then the earlier year. The Hot 100 is written `Hot`; other chart names drop a leading "Hot"; the R&B/Hip-Hop chart is written `R&B`.
- **Genre tag:** the matching version's infobox genres are appended to Picard's genres, independently of chart placement.
- **Comment layout:** code, a space, the details, then ` / ` and the existing comment. A code already present is replaced along with its details.
- **Substance case in the code:** lowercase for a passing mention. Uppercase when the theme is pervasive or when both substances appear.
- **Substance case in the details:** all caps for pervasive (`ALCOHOL`), all lowercase for passing (`alcohol`).
- **Mature themes:** lowercase means implied and uppercase explicit. Two or more of sex, violence, and self-harm give `m` if all are implied, otherwise `M`; exactly one uses its own letter. Crime appears only when that group is absent, and gambling only when the group and crime are absent. Violence is harm to others; self-harm is harm to oneself.
- **Language set to Clean by hand:** no words are listed.
- **Lyrics:** kept in the plugin cache. Never written to MP3s or sidecar files.
- **Caching:** only web lookups (lyrics, Wikipedia, themes) are cached. Billboard, language, the genre tag and the comment are recomputed on every Analyze.
- **Themes API:** regular Messages API for everything, including the backfill.
- **No API key:** themes are skipped and positions 3-4 show `?`. Billboard, lyrics, language, and instrumental detection still run.
- **Backups:** not a plugin feature. The user backs up the library before the backfill.
- **Re-reading tags in Mixxx:** **Import Metadata from File Tags** on the updated tracks. Other players are out of scope.
- **Versions of hit songs:** live, acoustic, instrumental, and re-recorded versions don't inherit the original's chart history. Remixes use their own history if they charted, otherwise the original's.
- **Junk comments:** dropped when the whole existing comment matches a known junk pattern.
- **ID3v1:** kept, written alongside ID3v2.4 (Picard's default).
- **Failed steps:** marked with `Unchecked` in the details. Expected gaps (no lyrics, no API key, no Billboard data) are not.
- **Run size:** the progress window appears for runs of more than 1 track, and a confirmation for runs of more than 22 uncached tracks. Both apply to automatic runs too.
