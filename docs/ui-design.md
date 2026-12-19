# DJ Advisory: UI and Workflow Design

Companion to `plan.md`. The comment format, detection rules, and components are defined there. This file covers what the user sees and does.

## Design Principles

- **Stay inside Picard.** The plugin adds a submenu, one review dialog, one progress window, and an options page. Everything else uses Picard's own windows: the file and album lists, the metadata view, and Save.
- **Nothing changes in the files until Picard's Save, and Save can't be undone.** The plugin only changes the comment, and the genre tag when Wikipedia supplies genres, in Picard's memory. Picard shows the old and new comment in its metadata view, like any other tag change. Before saving, **Use Original Value** in the metadata view reverts it.
- **Automatic first, correctable after.** Analysis runs when a ripped CD is matched. Any finding can be overridden in the review dialog, and overrides are kept on later re-runs.
- **Only public plugin API.** Picard 3's plugin API offers context-menu actions, Tools-menu actions, options pages, and dialogs parented to the main window. It has no API for adding docked panels or list columns, so the design avoids both. The Advisory column is a user-defined Picard custom column (see below).

## Where the Plugin Appears

```mermaid
flowchart LR
    subgraph Picard["Picard main window"]
        L["Left pane: unmatched files and clusters"]
        R["Right pane: albums and tracks"]
        MV["Metadata view: old and new tag values"]
        COL["Advisory custom column"]
        TM["Tools menu"]
    end
    CM["Right-click: DJ Advisory submenu"]
    RD["Review dialog"]
    PW["Progress window"]
    BI["Billboard import progress"]
    OP["Options > Plugins > DJ Advisory"]

    L --> CM
    R --> CM
    CM -->|Analyze, Re-analyze| PW
    CM -->|Review...| RD
    TM -->|Import Billboard Data...| BI
    OP -->|Import / Update| BI
    RD -->|OK updates comment| MV
    MV --> COL
```

### Context menu (files, tracks, albums, clusters)

```
DJ Advisory ▸  Analyze
               Re-analyze
               Review...
               Mark as Instrumental
```

| Action | What it does |
|---|---|
| **Analyze** | Fetches lyrics, the Wikipedia article, and themes only where they aren't cached, then recomputes Billboard matches and word detection, rebuilds the comment, and adds the article's genres to the genre tag. Cheap on tracks already analyzed, and picks up word-list edits and new Billboard data. |
| **Re-analyze** | Also fetches lyrics again (unless entered by hand) and the Wikipedia article, and re-runs the Claude call. Overrides set in the review dialog are kept. |
| **Review...** | Opens the review dialog for the selected tracks. |
| **Mark as Instrumental** | Sets the manual instrumental flag and rebuilds the comment. To undo it, uncheck **Instrumental** in the review dialog. |

Selecting an album or cluster applies the action to all of its tracks.

### Tools menu

```
Tools ▸ DJ Advisory ▸  Import Billboard Data...
                       Open Data Folder
```

- **Import Billboard Data...** starts the same import as the options page button.
- **Open Data Folder** opens the cache, Billboard database, and edited word lists in Explorer or Finder.

### Advisory column (one-time setup, in the README)

Picard 3's custom columns are defined with Picard scripting, in the **Manage custom columns...** dialog (right-click any column header). The README's Picard Setup section has the steps:
- **Column Title:** `Advisory`
- **Expression:** `$left(%comment%,4)`
- **Add to views:** File view and Album view

The column then shows the 4-character code for every track, and it can be sorted. It shows the first four characters of any comment, so a track that hasn't been analyzed shows the start of its old comment. Milestone 1 checks that it shows the comment on matched tracks as well as unmatched files.

Picard 3's list filter can also search the comment. Filtering for `Unchecked` finds tracks where a step failed and another **Analyze** may help. Filtering for `NoLyrics` finds tracks that need lyrics pasted by hand.

## Fresh CD Workflow

```mermaid
flowchart TD
    A["Rip CD to MP3<br/>Windows Media Player Legacy, 320 kbps"] --> B["Picard: Add Folder"]
    B --> C{"CD still in the drive?"}
    C -->|Yes| D["Tools > Lookup CD"]
    C -->|No| E["Lookup by tags, or Scan for fingerprints"]
    D --> F["Pick the release; files match to tracks"]
    E --> F
    F --> G["DJ Advisory analyzes the matched tracks"]
    G --> H["Check tags in the metadata view<br/>and codes in the Advisory column"]
    H --> I{"Any ? in a code,<br/>or a finding that looks wrong?"}
    I -->|Yes| J["DJ Advisory > Review..."]
    J --> H
    I -->|No| K["Save"]
    K --> L["Add the new files to the DJ software"]
```

Notes:
- Analysis starts when files are matched to tracks. Files matched together, such as a whole album after Lookup CD, are grouped into one run. A run of more than one track shows the progress window, and one of more than 22 uncached tracks also asks for confirmation, as for any other run.
- The comment appears as each track finishes.
- If the user corrects the artist or title after matching, the earlier lyrics lookup may be wrong. **Re-analyze** fetches lyrics again using the corrected tags. Billboard matching follows the corrected tags on any **Analyze**.
- The auto-run can be turned off in the options. Then the user runs **Analyze** on the album.

## Analysis Pipeline (per track)

```mermaid
sequenceDiagram
    participant P as Picard
    participant A as DJ Advisory
    participant C as Cache
    participant L as LRCLIB
    participant W as Wikipedia
    participant B as Billboard DB
    participant AI as Claude API

    P->>A: Files matched, or Analyze
    A->>C: Look up cached lyrics, Wikipedia result, themes, and overrides
    opt Lyrics not cached
        A->>A: Use lyrics embedded in the file, if any
        A->>L: GET exact match, then search
        L-->>A: Lyrics, not found, or instrumental
    end
    opt Wikipedia result not cached, and the option is on
        A->>W: Search, then the page source
        W-->>A: Article wikitext, or no matching article
        A->>A: Read the version by the track's artist
        opt Parser can't read it reliably, and a key is set
            A->>AI: Read the article excerpt
            AI-->>A: Placements, checked against the excerpt
        end
    end
    A->>B: Match artist and title
    B-->>A: Weekly peaks with years and weeks, and year-end ranks
    A->>A: Merge Wikipedia's entries, apply the genre filter
    alt Lyrics found
        A->>A: Detect cursing and profanity from word lists
        opt API key set and themes not cached
            A->>AI: Classify themes
            AI-->>A: Levels and evidence
        end
    else Instrumental
        A->>A: Positions 2-4 set to dash
    else No lyrics
        A->>A: Positions 2-4 set to ?
    end
    A->>C: Store lyrics, Wikipedia result, and themes
    A->>A: Apply overrides, build comment
    A->>P: Set comment and genre tag in memory
    P-->>P: Metadata view shows old and new values
```

The lookups run one after another, one request at a time. If a step fails, the other steps still finish, and the failed step's code position shows `?`. A Wikipedia failure is only logged: the local chart results are used, and the next **Analyze** tries again.

## Track Status

The review dialog shows one status per track.

```mermaid
stateDiagram-v2
    [*] --> NotAnalyzed
    NotAnalyzed --> Analyzing: Analyze, or matched with auto-run on
    Analyzing --> Complete: every step finished
    Analyzing --> NoThemes: finished, but no API key
    Analyzing --> Incomplete: a step failed
    NoThemes --> Analyzing: Analyze after adding a key
    Incomplete --> Analyzing: Analyze
    Complete --> Analyzing: Analyze or Re-analyze
```

| Status | Meaning |
|---|---|
| Not analyzed | The plugin has not run on this track. The comment is unchanged. |
| Analyzing | Queued or in progress. The comment is unchanged until done. |
| Complete | Every step finished. A NoLyrics result counts as complete, but positions 2-4 still show `?` because the content is unknown. |
| Complete, no themes | Every step finished except themes, which were skipped because no API key is set. Positions 3-4 show `?`. |
| Incomplete | A step failed, such as a network error. That step's position shows `?`, and the details end with `Unchecked`. |

Overrides set in the review dialog don't change the status.

## Review Dialog

Opened with **DJ Advisory > Review...**. It steps through the selected tracks with **Prev** and **Next**. It is modal: Picard waits until it closes. A run in progress keeps going, but skips the tracks open in the dialog until it closes.

```
┌─ DJ Advisory: Review ───────────────────────────────────────────────────────┐
│  Example Song · Example Artist · Example Album            Track 3 of 12      │
│  Code: 3Ca-   Status: Complete                         [◀ Prev]  [Next ▶]   │
├────────────────────────────────────┬────────────────────────────────────────┤
│  Lyrics   Source: LRCLIB   [Edit]  │  Billboard                             │
│ ┌────────────────────────────────┐ │   Weekly                               │
│ │ ...words with flagged cursing  │ │   ☑ 1987  Hot              #3  18 wks  │
│ │ and profanity highlighted...   │ │   ☑ 1987  R&B/Hip-Hop      #9  11 wks  │
│ │                                │ │   Year-end                             │
│ │                                │ │   ☑ 1987  Hot             #24          │
│ │                                │ │   ☑ 1987  R&B/Hip-Hop     #40       W  │
│ │                                │ │   Open Wikipedia article               │
│ │                                │ │                                        │
│ │                                │ │  Language  [Auto: Cursing ▾]  hell ×2… │
│ │                                │ │  Drugs     [Auto: none    ▾]           │
│ │                                │ │  Alcohol   [Auto: passing ▾]  "one mo… │
│ │                                │ │  Mature themes                         │
│ │                                │ │  Sex       [Auto: implied ▾]  "we did… │
│ │                                │ │  Violence  [Auto: none    ▾]           │
│ │                                │ │  Self-harm [Auto: none    ▾]           │
│ │                                │ │  Crime     [explicit ▾] ✎ set by you   │
│ │                                │ │  Gambling  [Auto: none    ▾]           │
│ │                                │ │                                        │
│ └────────────────────────────────┘ │                                        │
│  ☐ Instrumental                    │  [Reset to automatic]                  │
├────────────────────────────────────┴────────────────────────────────────────┤
│  Your note: [ Warmup opener                                              ]  │
│  Comment:   3Ca- 1987#3Hot 1987YE#24Hot H** D** alcohol / Warmup opener     │
├─────────────────────────────────────────────────────────────────────────────┤
│  [Re-analyze this track]                                  [Cancel]   [OK]   │
└─────────────────────────────────────────────────────────────────────────────┘
```

Chart names in the dialog are shown in full ("R&B/Hip-Hop"). The comment uses the short names from the chart-name table in `research/billboard-data.md`, writes the R&B/Hip-Hop chart as `R&B`, and shows only the best weekly and the best year-end entry.

### Header
- Title, artist, album, position within the selection, the current code, and the track status.
- If a step failed, the status line says which step and why, e.g. `Incomplete: lyrics lookup failed (network error)`, with a **Retry** link.
- Without an API key, the status reads `Complete, no themes`.
- For a track that hasn't been analyzed, the dialog shows `Not analyzed` and an **Analyze** button in place of the findings.

### Lyrics (left)
- Read-only by default, with profanity, cursing, substance quotes, and mature-theme quotes highlighted in distinct category colors. Quote matching ignores case and punctuation; unmatched quotes remain visible next to their dropdown.
- **Source** shows `File`, `LRCLIB`, `Entered by you`, `None found`, or `Instrumental`.
- **Edit** makes the text editable, for pasting lyrics when LRCLIB has none or fixing wrong ones. When the user leaves edit mode, the lyrics are saved to the cache, language detection re-runs at once, and the themes are re-classified with one Claude call. Lyrics entered by hand are never replaced by **Re-analyze**.
- **Instrumental** checkbox: checked when any automatic source detected it, with a note naming the source. Changing it is an override.

### Findings (right)
- **Billboard:** weekly matches with year, chart, peak, and weeks on chart, then year-end matches with year, chart, and rank. Every entry is listed, though the comment shows only the best weekly and the best year-end entry. Unchecking a match excludes it from the comment, so the next best entry takes its place. Unchecking a weekly match also removes it from the first code character. Exclusions are remembered. When a remix has no chart history of its own, a grey note says "Chart history of the original song; this remix didn't chart." Below the list, a grey note says "Genre chart data ends in 2018" for tracks whose first Hot 100 week, or release year, is 2019 or later, unless Wikipedia supplied entries.
  - **Wikipedia entries** have a `W` in the last column. The chart column shows the chart's own name as Wikipedia gives it ("Adult Contemporary", "Mainstream Rock Airplay"), not the short name it counts as. The tooltip names the article, the chart label as the article wrote it, the chart it counts as in the comment ("Counted as: Pop Airplay"), and adds "Read by Claude" for entries Claude read. Weeks on chart are blank (Wikipedia doesn't give them). A year from a table covering several years is shown as `~1983`; the tooltip gives the range and says whether the year is the song's US Hot 100 year or the range's first year. An **Open Wikipedia article** link opens the article in the browser. Wikipedia entries show even when no Billboard data is imported.
- **Layout:** every category is one row: label, dropdown, "set by you" mark, then its words or quotes on the same line, cut off with "…" when too long; the tooltip shows the full text, one quote per line. The right panel never scrolls. A long Billboard history scrolls inside its own frame of about six rows. The dialog opens at 1200×720 and fits a 1280×800 screen.
- **Language:** a dropdown with `Auto: <result>`, `Clean`, `Cursing`, and `Profanity`. The words found are listed next to it, unmasked. The override is for cases like a word-list match used in a harmless sense. Setting `Clean` removes the masked words from the comment.
- **Drugs** and **Alcohol:** dropdowns with `Auto: <result>`, `none`, `passing`, and `pervasive`. Claude's short lyric quotes appear next to each one in grey text; a quote not found in the displayed lyrics is marked "(not found in lyrics)".
- **Mature themes:** Sex, Violence, Self-harm, Crime, and Gambling, each a dropdown with `Auto: <result>`, `none`, `implied`, and `explicit`, with up to three lyric quotes next to it. Each theme is its own override.
- **Without an API key**, the dropdowns read `Auto: not checked`, with a note: "Themes were not checked (no API key)". Setting them by hand still works and replaces the `?` in positions 3-4; once any theme is set by hand, the others count as none.
- Any value the user changes shows a pencil mark (✎) and the words "set by you". **Reset to automatic** clears all overrides for this track.

### Comment (bottom)
- **Your note** is the existing comment, the part after ` / `. Editing it here avoids typing the separator by hand.
- If the original comment was dropped as junk, a grey line below shows it, e.g. `Dropped junk comment: Amazon.com Song ID: 123456`. Typing it into **Your note** brings it back.
- **Comment** is a live preview of the full comment, updated as values change.

### Saving behavior
- **Cache changes are immediate.** Edited lyrics, new Claude results, and overrides are saved to the cache as soon as they are made, and are kept even if the dialog is cancelled. They apply to the comment on the next **Analyze** or **OK**. Like everything in the cache, they are deleted after 30 days.
- **OK** sets the comments of all reviewed tracks in Picard's memory, including the edited notes. Files are still written only by Picard's Save.
- **Cancel** closes without changing any comment in Picard. Note edits are discarded; cache changes are not.
- **Re-analyze this track** is the same as the context-menu action, for one track.

Overrides live in the cache, keyed to the recording, so they apply again on the next Analyze even if the files were never saved.

## Progress Window

Shown for a multi-track run with uncached work, including automatic runs after a match. Fully cached runs skip it. A single-track run shows progress only through the Advisory column filling in.

```
┌─ DJ Advisory: Analyzing ─────────────────────────────┐
│  ████████████████░░░░░░░░░░░░   212 of 400           │
│  Now: Example Artist · Example Song                  │
│  Complete 198   No lyrics 9   Incomplete 5           │
│  About 16 minutes left                               │
│                                          [Cancel]    │
└──────────────────────────────────────────────────────┘
```

- Not modal: the user can keep working in Picard.
- The window opens immediately when a multi-track run has uncached work; fully cached runs skip it.
- **Cancel** stops after the current track. Finished tracks keep their results.
- Closing the window during a run is the same as **Cancel**.
- While Claude is asking the plugin to slow down (rate limits), the window says "Waiting for Claude rate limit" with the remaining wait.
- When the run ends, the window shows a summary and lists the incomplete tracks with their reasons. If themes were skipped for lack of an API key, the summary says so once instead of listing every track.
- The finished window has **Review** (the default button) and **Close**. **Review** closes the window and opens the review dialog on the run's analyzed tracks, in the order they were queued; tracks removed from Picard since are left out. A run that analyzed nothing (cancelled before the first track finished) shows only **Close**.

```
┌─ DJ Advisory: Analyzing ─────────────────────────────┐
│  ████████████████████████████   400 of 400           │
│  Finished                                            │
│  Complete 388   No lyrics 7   Incomplete 5           │
│  Done                                                │
│  ┌────────────────────────────────────────────────┐  │
│  │ Analysis finished. ...                         │  │
│  └────────────────────────────────────────────────┘  │
│                                 [Review]  [Close]    │
└──────────────────────────────────────────────────────┘
```
- Saving during a run is allowed. Tracks that finish after the save show as modified in Picard again and need another Save.

### Confirmation before a run

Before any run of more than 22 uncached tracks (a starting value, to be tuned), including an automatic run after a match:

```
┌─ DJ Advisory ────────────────────────────────────────────────┐
│  Analyze 400 tracks?                                         │
│                                                              │
│  120 are already analyzed; only their local checks re-run.   │
│  The other 280 need lyric and Wikipedia lookups and Claude   │
│  calls.                                                      │
│  This takes about 23 minutes.                                │
│                                                              │
│                                     [Cancel]   [Analyze]     │
└──────────────────────────────────────────────────────────────┘
```

**Time estimates** use separate averages for network-bound and local tracks, measured during the current run. Network timings are saved for later runs; local work defaults to zero until measured. Before any network timing exists, the estimate uses 3.5 seconds per network track. A full re-analysis of 17 tracks took 58 seconds (about 3.4 seconds per track). Without an API key, the dialog leaves out "Claude calls" and adds: "Themes will be skipped (no API key)." With the Wikipedia option off, it says "lyric lookups". A track counts as uncached when it needs a lyric, Wikipedia or Claude request.

## Backfill Workflow (existing library, once)

The existing library keeps its current tags. Its files are analyzed without matching them to MusicBrainz, so they stay in Picard's left pane.

```mermaid
flowchart TD
    A["Back up the music library"] --> B["Add one folder, a few hundred files"]
    B --> C["Do not run Lookup or Scan"]
    C --> D["Select all in the left pane"]
    D --> E["DJ Advisory > Analyze"]
    E --> F["Confirm the run"]
    F --> G["Progress window"]
    G --> H["Summary: complete, no lyrics, incomplete"]
    H --> I["Spot-check a few tracks with Review..."]
    I --> J["Save"]
    J --> K["Mixxx: select the updated tracks,<br/>Import Metadata from File Tags"]
    K --> M{"More folders?"}
    M -->|Yes| N["Remove saved files from Picard"]
    N --> B
    M -->|No| O["Done"]
```

- Picard gets slow with thousands of files loaded, hence a few hundred at a time.
- A cancelled or interrupted run can be resumed by running **Analyze** again. Cached lookups are not repeated.

## Options Page

**Options > Plugins > DJ Advisory**

```
┌─ DJ Advisory ───────────────────────────────────────────────────────┐
│  Claude                                                             │
│    API key:  [•••••••••••••••••••••]   ✓ Using ANTHROPIC_API_KEY    │
│    Model:    [claude-haiku-5-5        ]          [Test connection]  │
│                                                                     │
│  Word lists                                                         │
│    Cursing:    Default                      [Edit] [Restore default]│
│    Profanity:  Your copy (edited 2026-11-24)[Edit] [Restore default]│
│                                                                     │
│  Billboard data                                                     │
│    Weekly: Hot 1958-2026, 6 genre charts to 2018                    │
│    Year-end: Hot 1959-2025 · Imported 2026-11-20 [Import / Update]  │
│                                                                     │
│  Behavior                                                           │
│    ☑ Analyze automatically when a file is matched to a track        │
│    ☑ Treat "Instrumental" in a title as instrumental                │
│    ☑ Look up songs on Wikipedia (charts and genre)                  │
│                                                                     │
│  Data folder: C:\Users\...\DJ Advisory               [Open folder]  │
└─────────────────────────────────────────────────────────────────────┘
```

- The API key field is disabled, with a note, when the `ANTHROPIC_API_KEY` environment variable is set.
- The key is optional. With no key, the Claude section shows "Themes are off: no API key". Everything else still runs.
- **Test connection** sends one tiny request and reports success or the error message.
- **Word lists:**
  - Each list shows `Default` (the plugin's list, updated with the plugin) or `Your copy`.
  - The first **Edit** of a default list warns: "This makes your own copy in the data folder. From now on, updates to the plugin's default list won't reach you. Use Restore default to go back." After confirming, the copy opens in the system's default text editor.
  - Later **Edit**s open the user's copy directly.
  - **Restore default** deletes the user's copy, after confirming.
  - Changes apply on the next **Analyze**.
- **Look up songs on Wikipedia** is on by default. Off skips the lookup, the chart merge and the genre tag; cached results are kept for when it is turned back on.
- **Import / Update** downloads the Billboard datasets and shows a progress bar. Billboard matching is skipped (code position 1 shows `?`) until the first import. New data applies on the next **Analyze**.
- The sketch shows the coverage found in Phase 0 (see `research/billboard-data.md`).

## Errors and Messages

| Situation | What the user sees | Code effect |
|---|---|---|
| No Claude API key | No pop-up. The options page says "Themes are off: no API key". The review dialog header says `Complete, no themes`, and the run summary says once that themes were skipped. | Positions 3-4 `?` |
| Claude rate limit | The progress window says it is waiting; the run continues by itself | None, once it succeeds |
| Other Claude error | Retried once, then the reason in Review and in the run summary | Positions 3-4 `?` |
| LRCLIB unreachable | Retried twice (timeouts, lost connections, server errors), then the reason in Review and the run summary | Positions 2-4 `?` |
| Lyrics not found | `Source: None found` in Review, with a hint to paste lyrics | Positions 2-4 `?`, `NoLyrics` in the details; status Complete |
| Billboard data not imported | One message per session, with **Open Options** | Position 1 `?`, unless Wikipedia has entries |
| Wikipedia unreachable | Retried twice (timeouts, lost connections, server errors), then Picard's log only; the local chart results are used | None; the next **Analyze** tries again |
| Claude can't read a Wikipedia article | Picard's log only; the parser's result is used | None; the next **Analyze** asks again |
| File can't be saved, e.g. locked by the DJ software | Picard's own save error on that file | None |

Messages use plain wording and name the next step. Details go to Picard's log (**Help > View Error/Debug Log**).

The "Other Claude error" and "LRCLIB unreachable" rows also add `Unchecked` at the end of the details. The other rows are expected gaps and don't.

## Resolved UI Questions

1. **Auto-run:** on by default for a fresh install.
2. **Run thresholds:** the progress window for runs of more than one track, and a confirmation for runs of more than 22 uncached tracks. Both apply to every run, including automatic ones.
3. **Missed Billboard matches:** no search feature. A missed chart entry is typed by hand into the comment. Text typed after ` / ` survives re-runs. Text typed in the generated part, before ` / `, is replaced on the next Analyze or Re-analyze, so manual chart entries belong after the separator, e.g. `---- / 1972#4Country`.
4. **Cancel in the review dialog:** keeps comments in Picard unchanged. Cache changes made in the dialog stay.
