"""Pure progress statistics and messages for an analysis run."""

from __future__ import annotations

from dataclasses import dataclass, field

DEFAULT_TRACK_SECONDS = 3.5


@dataclass(frozen=True)
class TrackIssue:
    label: str
    problem: str


@dataclass
class RunStats:
    total: int
    processed: int = 0
    complete: int = 0
    no_lyrics: int = 0
    incomplete: list[TrackIssue] = field(default_factory=list)
    themes_skipped: bool = False

    def record(
        self,
        status: str,
        no_lyrics: bool,
        label: str,
        problem: str = "",
        themes_skipped: bool = False,
    ) -> None:
        self.processed += 1
        self.themes_skipped |= themes_skipped
        if status.lower().startswith("incomplete"):
            self.incomplete.append(TrackIssue(label, problem or "Analysis did not complete"))
        elif no_lyrics:
            self.no_lyrics += 1
        else:
            self.complete += 1

    def record_removed(self) -> None:
        """Advance progress for a file removed while the run was active."""
        self.processed += 1


def estimate_seconds(track_count: int, per_track: float) -> float:
    return max(0, track_count) * max(0.0, per_track)


def estimate_remaining(
    network_left: int,
    local_left: int,
    network_timings: list[float],
    local_timings: list[float],
    network_default: float,
) -> float:
    network_average = sum(network_timings) / len(network_timings) if network_timings else network_default
    local_average = sum(local_timings) / len(local_timings) if local_timings else 0.0
    return max(0, network_left) * max(0.0, network_average) + max(0, local_left) * max(0.0, local_average)


def format_duration(seconds: float) -> str:
    if seconds < 60:
        return "less than a minute"
    minutes = max(1, int(seconds / 60 + 0.5))
    return f"about {minutes} minute{'s' if minutes != 1 else ''}"


def confirmation_text(total: int, uncached: int, has_key: bool, per_track: float, wikipedia: bool = False) -> str:
    total = max(0, total)
    uncached = min(total, max(0, uncached))
    analyzed = total - uncached
    lines = [f"Analyze {total} track{'s' if total != 1 else ''}?"]
    if analyzed:
        lines.extend(("", f"{analyzed} are already analyzed; only their local checks will be rerun."))
    if uncached:
        lookups = "lyric and Wikipedia lookups" if wikipedia else "lyric lookups"
        lookup_work = f"{lookups} and Claude calls" if has_key else lookups
        lines.append(f"The other {uncached} need {lookup_work}.")
        lines.append(f"This takes {format_duration(estimate_seconds(uncached, per_track))}.")
    else:
        lines.append("All tracks are already analyzed; only their local checks will be rerun.")
    if not has_key and uncached:
        lines.append("Themes will be skipped (no API key).")
    return "\n".join(lines)


def summary_text(stats: RunStats, cancelled: bool, has_key: bool) -> str:
    lines = []
    if cancelled:
        lines.append("Analysis cancelled.")
    lines.append(
        f"Complete {stats.complete}   No lyrics {stats.no_lyrics}   Incomplete {len(stats.incomplete)}"
    )
    if stats.themes_skipped and not has_key:
        lines.append("Themes were skipped (no API key).")
    if stats.incomplete:
        lines.append("")
        lines.extend(
            f"{issue.label}: {issue.problem}" if issue.problem else issue.label
            for issue in stats.incomplete
        )
    return "\n".join(lines)