# DJ Advisory

A plugin for [MusicBrainz Picard 3](https://picard.musicbrainz.org/) that checks each song's lyrics and Billboard chart history, then writes a short code and summary into the Comment tag. A DJ can see at a glance whether a track was a hit and whether it has cursing, profanity, or adult themes. It works with any player that shows ID3 comments; it is tested with [Mixxx](https://mixxx.org/).

**Status:** in development. The plugin loads in Picard and has its options page; analysis is not built yet.

## Example

```
3Ca- 1987#3Hot 1987YE#24Hot H** D** alcohol / Warmup opener
```

- `3Ca-` is the 4-character code: best weekly chart peak #3, cursing, a passing mention of alcohol, no mature themes.
- `1987#3Hot 1987YE#24Hot` means #3 on the Hot 100 in 1987, and #24 on that year's year-end Hot 100.
- `H** D**` are the masked words found.
- `Warmup opener` is the comment the file already had.

The full format is in [docs/plan.md](docs/plan.md#comment-format).

## Data Limits

- **Billboard Hot 100, weekly:** 1958 to the current week.
- **Billboard Hot 100, year-end:** 1959 to last year. A new year is added after Billboard publishes it in December.
- **Billboard genre charts, weekly:** the open data **ends at the end of 2018**. Songs that charted from 2019 on only get Hot 100 entries.

  | Chart | Data from |
  |---|---|
  | Country | 1958 |
  | R&B/Hip-Hop | 1958 |
  | Latin | 1986 |
  | Pop | 1992 |
  | Rock | 2009 |
  | Dance/Electronic | 2013 |

- **Year-end genre charts:** not included; no open source was found.
- **Chart data sources** are third-party archives, and the chart data belongs to Billboard. A source could stop being available; the plugin keeps the data it already imported. Use is personal. Details are in [docs/research/billboard-data.md](docs/research/billboard-data.md).
- **Lyrics** come from LRCLIB, a free community database, so some songs have none. Instrumental tracks are recognized only when MusicBrainz, LRCLIB, or the title says so.
- **Themes** (alcohol, drugs, sex, violence, self-harm, crime, gambling) are classified by Claude and need an Anthropic API key. Without a key, everything else still works. The classification can be wrong; every finding can be corrected by hand.

## Documentation

| Document | Contents |
|---|---|
| [docs/plan.md](docs/plan.md) | Project plan: comment format, components, Picard settings, milestones, decisions |
| [docs/ui-design.md](docs/ui-design.md) | Menus, review dialog, progress window, options page, and workflows |
| [docs/research/billboard-data.md](docs/research/billboard-data.md) | Phase 0 research on Billboard data sources and coverage |
| [docs/plan-v1.md](docs/plan-v1.md) | The original plan, kept for reference |

## Development

Tested with Picard 3.0.5.

**Load the plugin from this folder** (edits take effect when Picard restarts):
1. In Picard, open **Options > Plugins** and choose to install a plugin.
2. On the **Local** tab, select this folder and check **Load in-place (ignore git)**.
3. Enable DJ Advisory, then restart Picard after each code change.

**Run the tests** (they don't need Picard):

```
python3 -m venv .venv
.venv/bin/pip install pytest
.venv/bin/python -m pytest tests
```

## License

GPL-3.0. See [LICENSE](LICENSE).
