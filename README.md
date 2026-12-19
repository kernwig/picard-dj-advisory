# DJ Advisory

A plugin for [MusicBrainz Picard 3](https://picard.musicbrainz.org/) that checks each song's lyrics and Billboard chart history, then writes a short code and summary into the Comment tag. A DJ can see at a glance whether a track was a hit and whether it has cursing, profanity, or adult themes. It works with any player that shows ID3 comments; it is tested with [Mixxx](https://mixxx.org/).

**Status:** in development. Analyze, Re-analyze, Review..., and Mark as Instrumental work, with lyrics from the file or LRCLIB, cursing and profanity detection, and theme classification with Claude. Billboard data can be imported from the Tools menu or options page, and each song's Wikipedia article adds later genre chart peaks, year-end genre ranks, and genres. Automatic analysis on match, multi-track progress, and large-run confirmation are implemented. Backfill works on unmatched files; add them in batches of a few hundred.

## Example

```
3Ca- 1987#3Hot 1987YE#24Hot H** D** alcohol / Warmup opener
```

- `3Ca-` is the 4-character code: best weekly chart peak #3, cursing, a passing mention of alcohol, no mature themes.
- `1987#3Hot 1987YE#24Hot` means #3 on the Hot 100 in 1987, and #24 on that year's year-end Hot 100. The comment shows only the best weekly peak and the best year-end rank; the review dialog lists every chart. The R&B/Hip-Hop chart is written `R&B`, as in `1999#2R&B`.
- `H** D**` are the masked words found.
- `Warmup opener` is the comment the file already had.

The full format is in [docs/plan.md](docs/plan.md#comment-format).

## Data Limits

- **Billboard Hot 100, weekly:** 1958 to the current week.
- **Billboard Hot 100, year-end:** 1959 to last year. A new year is added after Billboard publishes it in December.
- **Billboard genre charts, weekly:** the open data **ends at the end of 2018**. For later songs, genre chart peaks come only from the song's Wikipedia article, when it lists them.

  | Chart | Data from |
  |---|---|
  | Country | 1958 |
  | R&B/Hip-Hop | 1958 |
  | Latin | 1986 |
  | Pop | 1992 |
  | Rock | 2009 |
  | Dance/Electronic | 2013 |

- **Year-end genre charts:** taken from each song's Wikipedia article, when it lists them. No open source has the full lists.
- **Wikipedia** is read for every analyzed song (an option, on by default). Only US Billboard charts are used, and only genre charts that fit the song's genres; the Hot 100 always counts. An article that covers several recordings of a song (such as "Misty") is used only for the recording by the track's artist. When that can't be told apart, or the chart rows can't be read, Claude reads the article if an API key is set; otherwise the song gets no Wikipedia data. Wikipedia text is CC BY-SA; the plugin reads it for your own use.
- **Chart data sources** are third-party archives, and the chart data belongs to Billboard. A source could stop being available; the plugin keeps the data it already imported. Use is personal. Details are in [docs/research/billboard-data.md](docs/research/billboard-data.md).
- **Lyrics** come from LRCLIB, a free community database, so some songs have none. Instrumental tracks are recognized only when MusicBrainz, LRCLIB, or the title says so.
- **Themes** (alcohol, drugs, sex, violence, self-harm, crime, gambling) are classified by Claude and need an Anthropic API key. Without a key, everything else still works. The classification can be wrong; every finding can be corrected by hand.

## Picard Setup

Tested with Picard 3.0.5. Settings are under **Options > Options...** (on macOS: **Picard > Settings...**, or **Preferences...** on older macOS).

### Install the plugin

Until DJ Advisory is published, load it from a local copy of this folder, as described under [Development](#development).

### Picard settings

Most of these are Picard's defaults; check them once.

| Options page | Setting | Set to | Why |
|---|---|---|---|
| **Tags** | Write tags to files | On (default) | Picard saves the comment and other tags to the files. |
| **Tags** | Clear existing tags | Off (default) | Keeps tags MusicBrainz doesn't supply, such as BPM and key written by DJ software. |
| **Tags > ID3** | ID3v2 Version | 2.4 (default) | The version DJ Advisory is tested with. |
| **Tags > ID3** | ID3v2 text encoding | UTF-8 (default) | Accented characters display correctly. |
| **Tags > ID3** | Also include ID3v1 tags in the files | On (default) | Kept for old players. ID3v1 holds only 30 characters per field, so its copy of the comment is cut short; players that read ID3v2, including Mixxx, show the full comment. |
| **File Naming** | Rename files when saving, Move files when saving | Off (default), unless you want Picard to organize files | DJ software finds tracks by file location; renaming or moving them can break its library. |
| **Metadata** | Use track relationships | **On** (default is off) | Lets Picard mark instrumental recordings, so their code shows `-` instead of `?` for language and themes. Lookups get a little slower, and Picard adds tags such as performers and lyricists. |
| **Metadata > Genres** | Use genres from MusicBrainz | **On** (default is off) | Without it, Picard doesn't fill in the genre. |
| **Lookup > Fingerprinting** | Use AcoustID fingerprinting | On (default), with an API key | Identifies tracks by their sound when tags and CD lookup fail. Click **Get API key...** for a free key and paste it in. |
| **Lookup > CD Lookup** | CD lookup device | Your CD drive | Used by **Tools > Lookup CD**. |
| **Cover Art** | Embed images into tags | On (default) | DJ software can show the cover. Under **Cover Art > Processing**, **Resize images saved to tags** keeps files small. |

### DJ Advisory settings

The plugin's own settings are on the **Plugins > DJ Advisory** options page.

| Section | Setting | Default | What it does |
|---|---|---|---|
| **Claude** | API key | Empty | Needed only for theme classification, and for Wikipedia articles the plugin can't read on its own. See [Claude API key](#claude-api-key-optional) below. |
| **Claude** | Model | `claude-haiku-5-5` | The Claude model that classifies themes. Claude Haiku 5.5 is Anthropic's fast, low-cost model for classification. Clearing the field goes back to the default. **Test connection** sends one tiny request and shows whether the key and model work. |
| **Word lists** | Cursing, Profanity | Default | **Edit** opens the list in a text editor. The first edit makes your own copy in the data folder, and from then on plugin updates to the default list don't reach you. **Restore default** deletes your copy. |
| **Billboard data** | Import / Update | Button | Downloads Billboard chart data and shows its coverage and import date. Billboard matching is skipped until the first import. |
| **Behavior** | Analyze automatically when a file is matched to a track | On | Analyzes tracks as soon as Picard matches them, such as after a CD lookup. |
| **Behavior** | Treat "Instrumental" in a title as instrumental | On | A title such as "Song (Instrumental)" gets `-` for language and themes without a lyrics lookup. |
| **Behavior** | Look up songs on Wikipedia (charts and genre) | On | Reads the song's Wikipedia article for chart placements the Billboard data lacks, and adds the article's genres to the genre tag. Off skips it. |
| | Data folder | | Where the plugin keeps its cache, chart data, and your word lists. **Open folder** shows it. **Tools > DJ Advisory > Open Data Folder** does the same. |

#### Claude API key (optional)

Theme classification (alcohol, drugs, sex, violence, and so on) needs an Anthropic API key. Without one, everything else still works, and the code's last two characters show `?`. To get a personal key, follow [Get an API key](https://platform.claude.com/docs/en/get-api-key).

Either enter the key in the **API key** field, or set the `ANTHROPIC_API_KEY` environment variable, which keeps the key out of Picard's settings file. When the variable is set, the field is greyed out and says the variable is in use.
- **Windows:** **Settings > System > About > Advanced system settings > Environment Variables**, add a user variable, then restart Picard.
- **macOS:** apps started from the Dock or Finder don't see variables set in a terminal profile. Run `launchctl setenv ANTHROPIC_API_KEY <key>` in Terminal (it lasts until the next restart), then start Picard.

Each song is one Claude request of about 1,500 tokens. At Claude Haiku 5.5's price ($0.10 per million input tokens and $0.50 per million output tokens), that is a few hundredths of a cent per song, or a few dollars for a 13,000-track library. Results are cached, so a song is classified once unless you Re-analyze it or edit its lyrics. Occasionally Claude also reads a Wikipedia article that the plugin can't read on its own; that is one more request of a few thousand tokens, also cached.

### Advisory column

Add a column that shows each track's 4-character code next to the title:
1. Right-click any column header in Picard's file or album list and choose **Manage custom columns...**.
2. Click **New**, then set:
   - **Column Title:** `Advisory`
   - **Expression:** `$left(%comment%,4)`
   - **Add to views:** both File view and Album view
3. Save and close the dialog.

The column shows the first four characters of any comment, so a track that hasn't been analyzed shows the start of its old comment.

## Using DJ Advisory

Right-click files, tracks, albums, or clusters and open the **DJ Advisory** submenu:

| Action | What it does |
|---|---|
| **Analyze** | Looks up lyrics and the Wikipedia article where they aren't cached yet, then rebuilds the comment and adds the article's genres to the genre tag. Running it again is quick and picks up word-list edits. |
| **Re-analyze** | Also looks up the lyrics and the Wikipedia article again, for example after correcting the artist or title. Lyrics you entered by hand are kept. |
| **Review...** | Opens the review dialog: the lyrics with flagged words highlighted, chart matches, and the findings. Any finding can be changed, and lyrics can be pasted with **Edit**. **OK** updates the comments; **Cancel** leaves them as they were. |
| **Mark as Instrumental** | Marks the track as instrumental, so its code shows `-` for language and themes. Uncheck **Instrumental** in the review dialog to undo it. |

The comment and genre tag change only in Picard's memory. Picard's metadata view shows the old and new values, and nothing is written to the file until you **Save**. Genres are only added: Picard's own genres stay first, and a genre already present (ignoring capitals) isn't added twice.

Lyrics lookups go to LRCLIB about one per second, and each song not yet cached adds two Wikipedia requests, so an album takes a minute or two. Everything the plugin caches, including lyrics you entered and your review-dialog changes, is deleted after 30 days, so review a batch within a month of analyzing it. A plugin update that changes what the cache holds clears it, so the next Analyze looks everything up again. A lyrics lookup that LRCLIB can't answer appears in Picard's log (**Help > View Error/Debug Log**) as a network error for `lrclib.net` with code 404. That is normal and means the song isn't in LRCLIB.

### Mixxx

- After saving tracks that are already in the Mixxx library, select them in Mixxx and use **Import Metadata from File Tags**. A library rescan only adds new files.
- If Mixxx is set to write its library metadata to file tags, it can overwrite new comments with the copy in its library. Re-import from file tags before editing those tracks in Mixxx.
- Mixxx search ignores case, so `comment:d` finds both passing and pervasive drug mentions. Search a whole code, such as `comment:-Cd-`, or a detail word, such as `DRUGS`, to narrow it down.

## Documentation

| Document | Contents |
|---|---|
| [docs/plan.md](docs/plan.md) | Project plan: comment format, components, Picard settings, milestones, decisions |
| [docs/ui-design.md](docs/ui-design.md) | Menus, review dialog, progress window, options page, and workflows |
| [docs/research/billboard-data.md](docs/research/billboard-data.md) | Research on Billboard data sources and coverage, including Wikipedia song articles |

## Development

**Load the plugin from this folder** (edits take effect when Picard restarts):
1. In Picard's settings, open **Plugins** and click **Install Plugin...**.
2. On the **Local** tab, select this folder, check **Load in-place (ignore git)**, and click **Install...**.
3. Enable DJ Advisory, then restart Picard after each code change.

**Run the tests** (no network; the core tests don't need Picard, and the rest need Picard and PyQt6 installed in the virtual environment):

```
python3 -m venv .venv
.venv/bin/pip install pytest
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests
```

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
