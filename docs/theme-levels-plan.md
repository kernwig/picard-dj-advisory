# Theme Levels and Compact Review: Plan

Mature themes get two strengths, **implied** and **explicit**, like the
drugs/alcohol levels. The review dialog shows every category on one row
(label, dropdown, "set by you" mark, quotes or words) and the right panel no
longer scrolls. The dialog fits a 1280×800 screen.

Out of scope: converting old cached true/false results (delete the cache
after upgrading); separate highlight colours for implied and explicit.

## Code position 4

- Case shows strength: lowercase is implied, uppercase is explicit:
  `s/S` sex, `v/V` violence, `h/H` self-harm, `c/C` crime, `g/G` gambling.
- **The M group** is sex, violence and self-harm:
  - two or more of them, at least one explicit → `M`;
  - two or more, all implied → `m`;
  - exactly one → its own letter (`s/S`, `v/V`, `h/H`).
- The order stays fixed: M group > crime > gambling. Strength never changes
  which theme wins. `c/C` appears only when none of sex, violence or
  self-harm is present; `g/G` only when none of those and no crime.
- `-` no themes, `?` not classified, instrumental tracks get `-`.
- The comment-detection pattern accepts `m M s S v V h H c C g G`.

| Themes found                                     | Code |
|--------------------------------------------------|------|
| implied violence + explicit self-harm            | `M`  |
| implied sex + implied self-harm                  | `m`  |
| implied sex + implied violence + explicit crime  | `m`  |
| explicit violence only                           | `V`  |
| implied self-harm + explicit crime               | `h`  |
| explicit crime + implied gambling                | `C`  |
| implied gambling only                            | `g`  |

```
group = [(letter, level) for sex/violence/self_harm if present]
if len(group) >= 2: return 'M' if any explicit else 'm'
if group: return letter, upper if explicit
for crime, gambling: if present: return letter, upper if explicit
return '-'
```

## Details

Theme words follow the drugs pattern, in theme order after the substance
words: `sex`/`SEX`, `violence`/`VIOLENCE`, `self-harm`/`SELF-HARM`,
`crime`/`CRIME`, `gambling`/`GAMBLING`.

## Claude

- Each theme returns `quotes` first, then `level`: `none`, `implied`, or
  `explicit`.
- Implied: suggestion, innuendo, aftermath, or a non-graphic reference.
  Explicit: a graphic or direct description of the act.
- Romance, flirting, kissing, or attraction on its own is `none` for sex.

| Theme     | Implied                                  | Explicit                                    |
|-----------|------------------------------------------|---------------------------------------------|
| Sex       | "take me to your bedroom and lock the door", "we didn't sleep at all last night" | "I want to feel you inside me", "jacking off" |
| Violence  | "he won't be coming home tonight"        | "I put two in his chest"                    |
| Self-harm | "I just want to disappear for good"      | "razor on my wrist again"                   |
| Crime     | "we hit a lick last night"               | "we robbed the store at gunpoint"           |
| Gambling  | "letting it ride on red"                 | "lost the rent money at the casino"         |

## Analysis and overrides

- `Findings.themes` becomes a dict `{theme: "implied" | "explicit"}`; `none`
  is left out. An empty dict means no themes; `None` means not classified.
- One override per theme: `theme_sex`, `theme_violence`, `theme_self_harm`,
  `theme_crime`, `theme_gambling`, each holding a level. The old `themes`
  list override is removed. "Reset to automatic" clears all overrides.
- Old cached results with `present: true/false` read as not classified (`?`).

## Review dialog

```
Billboard
  ...
Language   [Auto: Cursing ▾]   ✎ set by you   H** ×2, D** ×1
Drugs      [Auto: passing ▾]                  “rolling up a blunt”
Alcohol    [Auto: none ▾]
Mature themes
Sex        [Auto: implied ▾]   ✎ set by you   “we didn't sleep at all last night”
Violence   [Auto: none ▾]
Self-harm  [Auto: none ▾]
Crime      [Auto: explicit ▾]                 “we robbed the store at gunpoint”
Gambling   [Auto: none ▾]
[Reset to automatic]
```

- Each row: label, dropdown (`Auto: …`, then `none`/`implied`/`explicit` for
  themes), a per-row "set by you" mark that keeps its space when hidden, and
  the quotes or words to its right.
- The right-hand text stays on one line and is cut off with "…" when too
  long; its tooltip shows the full text, one quote per line.
- A quote that can't be found in the lyrics gets "(not found in lyrics)".
- Quoted lines stay highlighted in the lyrics: substance colour for drugs and
  alcohol, theme colour for themes.
- No scroll area around the right panel. A long Billboard history scrolls
  inside its own capped frame instead.
- The dialog opens at 1200×720 with a minimum size of 900×600, so it fits a
  1280×800 screen with the macOS menu bar and title bar.

## Steps

1. This document.
2. `core/comment.py`: levels, the M-group rule, detail words, detection
   pattern; tests.
3. `core/themes.py` schema/prompt/parsing and `core/analysis.py` per-theme
   overrides; tests.
4. `ui/review_dialog.py`: row layout without scrolling; offscreen layout check.
5. Docs: `ui-design.md`, `plan.md`, README, session handoff.
