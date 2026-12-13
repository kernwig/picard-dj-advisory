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
2. **Billboard chart history**: the weekly peak and its year on every chart the track appeared on, plus its rank on each year-end chart it made.
3. **Language**: cursing (mild) and profanity (strong) words, masked to the first letter plus `**` (`hell` -> `H**`).
4. **Themes** via Claude: alcohol, drugs, sexual content, violence, self-harm, crime, gambling. Optional: without an Anthropic API key, this step is skipped and everything else still works.
5. An **advisory comment** combining all of the above, with a 4-character at-a-glance code.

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
| HTTP to LRCLIB and Claude | `api.web_service.get_url` / `post_url` support arbitrary URLs, JSON bodies, and custom headers. |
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
| Billboard | Local chart database | No | Recomputed |
| Language | Word lists | No | Recomputed |
| Themes | Claude | Yes | Classified only if not cached and a key is set |
| Comment | All of the above, plus overrides | No | Rebuilt |

So word-list edits and new Billboard data take effect on the next **Analyze** without any web calls. **Re-analyze** also refetches lyrics (unless entered by hand) and re-runs Claude.

## Comment Format

```
<code> <details>[ / <existing comment>]
```

### Code (always 4 characters)

| Pos | Meaning | Values |
|---|---|---|
| 1 | Best weekly peak across all Billboard charts | `1`-`9`; `-` if not charted or no peak in the top 9; `?` if no Billboard data is imported. Year-end ranks don't affect it. |
| 2 | Language | `P` profanity, `C` cursing, `-` clean, `?` no lyrics |
| 3 | Substances | See the table below |
| 4 | Mature themes, highest precedence first | `M`/`m` two or more of sex, violence, self-harm; `S`/`s` sex, `V`/`v` violence, `H`/`h` self-harm, `C`/`c` crime, `G`/`g` gambling, `-` none, `?` no lyrics |

Mature theme definitions:
- **Sex** (`S`): sexual activity or innuendo. Romance, flirting, and kissing alone don't count.
- **Violence** (`V`): actual or suggested harm to others, such as fighting, assault, or murder. Merely mentioning military service, soldiers, a tour of duty, veterans, police, or weapons does not count unless the lyric suggests someone is hurt or killed.
- **Self-harm** (`H`): harm to oneself, such as suicide, self-injury, or wanting to die.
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
1. **Billboard.** Each entry is the year, `#`, the position, and the chart name, with no spaces.
   - **Weekly peak**, one entry per chart: the year the peak was first reached, then the peak: `1987#3Hot`, `1994#7Country`. Entries are listed best peak first (ties go to the Hot 100). This includes peaks of #10 and lower.
   - **Year-end rank**, one entry per chart for each year the song made that chart's year-end list: the year, `YE`, then the rank: `1987YE#24Hot`. Year-end entries follow the weekly entries, in year order.
   - **Chart names** come from the fixed short-name table in `research/billboard-data.md`. The Hot 100 is written `Hot`. Other charts drop a leading "Hot" and their spaces, so no other chart name starts with `Hot`: "Hot Country Songs" becomes `Country`, "Hot R&B/Hip-Hop Songs" becomes `R&B/Hip-Hop`.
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
- Generated details never contain ` / `. Chart names that include a slash keep it unspaced (`R&B/Hip-Hop`), so they never look like the separator.
- **First run** (no code present): the whole existing comment is kept after ` / `, even if it contains slashes. The exception is a known junk comment (next bullet).
- **Junk comments are dropped.** On the first run, an existing comment is dropped when the *whole* comment matches a pattern in the plugin's `data/junk_comments.txt`, such as a store ID (`Amazon.com Song ID: 123456`), a bare URL, or a ripper or encoder stamp. Comments with any other text are kept whole. Each dropped comment is written to Picard's log, and the review dialog shows it.
- **Re-runs** (comment matches the parse regex): replace the code and everything up to the first ` / `. Keep the text after it, trimmed of surrounding spaces, including any slashes it contains. If there is no ` / `, the remainder is generated text and is replaced entirely.
- An empty existing comment produces no ` / `. Empty details produce no extra space: `---- / Warmup opener`.

### Examples

```
3C-- 1987#3Hot 1987YE#24Hot H**
-PDM F** S** D** drugs ALCOHOL SEX violence
7-a- 1994#7Country alcohol / Warmup opener
2--- 1999#2R&B/Hip-Hop 1999#14Hot 1999YE#11R&B/Hip-Hop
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
- Tables: lyrics (including "not found", "instrumental", and lyrics entered by hand), themes, overrides (from the review dialog, including Billboard exclusions and the manual instrumental flag), and run timings for time estimates.
- **Keys:** the MusicBrainz recording ID when known, otherwise normalized artist + title + duration. On lookup, durations within 2 seconds count as the same track (rounding would split durations that straddle a boundary, such as 180.9 and 181.1 seconds). When a file gains a recording ID (it gets matched), its fallback entry is reused if there is no entry for that recording ID, so hand-entered lyrics and overrides are kept. An existing recording-ID entry remains authoritative.

### Lyrics (`lyrics.py`)

1. **Embedded lyrics** already in the file (Picard's `lyrics` tag) are used first. This is rare. They are left in the file untouched.
2. **LRCLIB `GET /api/get`** by artist, title, album, and duration via `web_service.get_url`. This needs the duration within about 2 seconds and close names.
3. **LRCLIB `GET /api/search`** by artist and title when the exact lookup finds nothing. Pick the best result by name similarity and duration.
- Requests send an identifying User-Agent (plugin name, version, and repo URL), as LRCLIB asks.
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
  - Year-end Hot 100 from Wikipedia, 1959-2025, gaining a year each December.
  - Six weekly genre charts (Country, R&B/Hip-Hop, Latin, Pop, Rock, Dance/Electronic) from `pdp2600/chartscraper`. That data ends at 2018-12-31, so songs from 2019 on only get Hot 100 entries. The README states this limit, and the review dialog notes it.
  - No year-end genre charts; no open source was found.
- The plugin uses one source per chart. A secondary Hot 100 source is documented in the research; switching to it means a plugin update.
- **Import Billboard Data** (Tools menu or options page) downloads the chosen datasets and builds a local SQLite database in the data folder. That keeps large data files out of the plugin repo.
- Per chart, store the weekly peak position, the date the peak was first reached, total weeks on chart, and every year-end rank with its year.
- **Matching**, kept fast so it doesn't freeze Picard:
  1. Normalize artist and title: lowercase; strip `(feat. ...)`, remaster and radio-edit suffixes, and punctuation. Keep markers of a different version, such as `(Live)`, `(Acoustic)`, `(Instrumental)`, `(Remix)`, or `(Taylor's Version)`, so those versions are matched as themselves first. A re-recording with an unchanged title can't be told apart and will still match.
     - **Remixes fall back to the original.** A remix (a title marked "Remix", "Mix", "Dub", or "Extended") is matched as itself first, so a remix that charted on its own, such as "Macarena (Bayside Boys Mix)", keeps its own history. If the remix has no chart history, the original song's history is used. Live, acoustic, instrumental, and re-recorded versions don't fall back.
  2. Split artist credits on `&`, `and`, `,`, `feat.`, `featuring`, `x`, and `with`, so "A & B" matches "A featuring B".
  3. Look up exact normalized matches in an indexed table.
  4. Only if none is found, fuzzy-match with `difflib` among entries that share the first artist's normalized name, with a conservative threshold.
- Match each track against all charts; no genre mapping is needed.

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

- Anthropic API key (the `ANTHROPIC_API_KEY` environment variable takes priority), model ID with a connection test, word-list editing, Billboard import status and button, the auto-analyze and title-instrumental toggles, and the data folder.

## Picard Settings

The step-by-step setup, with each setting's options page and label as they appear in Picard 3.0.5, is in the README's **Picard Setup** section. In short: keep the tag defaults (ID3v2.4, UTF-8, ID3v1 also written, existing tags not cleared, no renaming or moving), and turn on **Use track relationships** and **Use genres from MusicBrainz**, which are off by default. Also add an AcoustID key and the Advisory custom column.

## Safety

- Nothing is written until Save. Picard shows old and new values for review first, and **Use Original Value** in the metadata view reverts a change before saving. After Save there is no undo.
- Saving rewrites the file's whole tag, not just the comment: Picard saves ID3v2.4, writes ID3v1 by default, and updates the file's modified date ("Preserve timestamps" is off by default). Other tags keep their values. Milestone 1's before-and-after tag comparison is complete.
- The backfill never matches files to MusicBrainz, so tag values other than the comment stay the same.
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
├── themes.py                   # Claude calls through Picard's web service
├── core/                       # no Picard or Qt imports; runs and tests outside Picard
│   ├── analysis.py             # findings, overrides, and status for one track
│   ├── lrclib.py               # LRCLIB request parameters and search-result choice
│   ├── themes.py               # Claude prompt, request body, and reading the answer
│   ├── normalize.py            # artist and title normalization shared by matching
│   ├── comment.py              # build and parse the comment
│   ├── language.py             # word detection and masking
│   ├── wordlists.py            # default word lists and the user's edited copies
│   ├── chartdb.py              # parse chart data, build the SQLite chart database, match tracks
│   ├── cache.py                # lyrics, themes, overrides, and timings in SQLite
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
└── tests/                      # tests for core/; run with: .venv/bin/python -m pytest tests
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

Theme levels (implied/explicit) and the compact review layout are specified in the Comment Format, Themes, and UI sections above; there is no separate theme-level plan.

## Decisions

- **Platform:** Picard 3 plus a plugin. No standalone app. Discogs and Beatport are not used.
- **Name:** DJ Advisory (`picard-dj-advisory`). Not tied to any one player.
- **Cursing vs. profanity:** mild words are cursing and strong words are profanity. Both lists are editable; edits are a copy in the data folder.
- **Billboard charts:** the weekly Hot 100 (1958 to now), the year-end Hot 100 (1959 on), and six weekly genre charts whose open data ends in 2018. Sources and limits are in `research/billboard-data.md`.
- **Billboard digit:** best weekly peak across all charts. Year-end ranks appear only in the details.
- **Billboard details:** `<year>#<peak><chart>` for weekly peaks and `<year>YE#<rank><chart>` for year-end ranks. The Hot 100 is written `Hot`; other chart names drop a leading "Hot".
- **Comment layout:** code, a space, the details, then ` / ` and the existing comment. A code already present is replaced along with its details.
- **Substance case in the code:** lowercase for a passing mention. Uppercase when the theme is pervasive or when both substances appear.
- **Substance case in the details:** all caps for pervasive (`ALCOHOL`), all lowercase for passing (`alcohol`).
- **Mature themes:** lowercase means implied and uppercase explicit. Two or more of sex, violence, and self-harm give `m` if all are implied, otherwise `M`; exactly one uses its own letter. Crime appears only when that group is absent, and gambling only when the group and crime are absent. Violence is harm to others; self-harm is harm to oneself.
- **Language set to Clean by hand:** no words are listed.
- **Lyrics:** kept in the plugin cache. Never written to MP3s or sidecar files.
- **Caching:** only web lookups (lyrics, themes) are cached. Billboard, language, and the comment are recomputed on every Analyze.
- **Themes API:** regular Messages API for everything, including the backfill.
- **No API key:** themes are skipped and positions 3-4 show `?`. Billboard, lyrics, language, and instrumental detection still run.
- **Backups:** not a plugin feature. The user backs up the library before the backfill.
- **Re-reading tags in Mixxx:** **Import Metadata from File Tags** on the updated tracks. Other players are out of scope.
- **Versions of hit songs:** live, acoustic, instrumental, and re-recorded versions don't inherit the original's chart history. Remixes use their own history if they charted, otherwise the original's.
- **Junk comments:** dropped when the whole existing comment matches a known junk pattern.
- **ID3v1:** kept, written alongside ID3v2.4 (Picard's default).
- **Failed steps:** marked with `Unchecked` in the details. Expected gaps (no lyrics, no API key, no Billboard data) are not.
- **Run size:** the progress window appears for runs of more than 1 track, and a confirmation for runs of more than 22 uncached tracks. Both apply to automatic runs too.
