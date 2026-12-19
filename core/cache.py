"""The plugin's own SQLite cache: web lookup results and the user's overrides.

Only results from web services (lyrics, Wikipedia, Claude themes) are cached.
Billboard matches, word detection, and the comment are recomputed on every Analyze.

Everything expires: each time the cache opens, rows older than MAX_AGE_DAYS
are deleted (lyrics, themes, Wikipedia results and overrides, each by the time
it was written), and then the tracks left with nothing. The plugin usually
sees a track once, so the cache only has to last through a backfill session and
a later review.

A cache written under another SCHEMA_VERSION is deleted whole when it opens,
and rebuilt empty. Bump SCHEMA_VERSION with any incompatible change: a change
to the tables, or to what a cached row means (for example a Wikipedia parser
change that would read cached pages differently).

Tracks are identified by MusicBrainz recording ID when known. Otherwise by
artist + title + duration, where durations within 2 seconds count as the same
track. When a track gains a recording ID, its fallback entry is reused, so
hand-entered lyrics and overrides carry over.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from typing import Any

from .normalize import artist_keys, normalize_title

# 3: rows expire after MAX_AGE_DAYS (overrides gained a time); the Wikipedia
#    parser picks the original of several versions by one artist.
# 4: weekly Wikipedia entries keep a table's year range (year_to).
# 5: the themes prompt's narrower self_harm definition (cached themes would differ).
SCHEMA_VERSION = 5
DURATION_TOLERANCE = 2  # seconds
MAX_AGE_DAYS = 30
MAX_AGE_SECONDS = MAX_AGE_DAYS * 24 * 60 * 60

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY,
    recording_id TEXT UNIQUE,
    artist_key TEXT NOT NULL,
    title_key TEXT NOT NULL,
    duration INTEGER
);
CREATE INDEX IF NOT EXISTS tracks_fallback ON tracks (artist_key, title_key);
CREATE TABLE IF NOT EXISTS lyrics (
    track_id INTEGER PRIMARY KEY REFERENCES tracks (id),
    status TEXT NOT NULL,       -- found, none, instrumental
    text TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,       -- file, lrclib, user
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS themes (
    track_id INTEGER PRIMARY KEY REFERENCES tracks (id),
    result TEXT NOT NULL,       -- JSON from the classifier
    model TEXT NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS wiki (
    track_id INTEGER PRIMARY KEY REFERENCES tracks (id),
    article TEXT NOT NULL DEFAULT '',
    payload TEXT,
    fetched_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS overrides (
    track_id INTEGER NOT NULL REFERENCES tracks (id),
    name TEXT NOT NULL,
    value TEXT NOT NULL,        -- JSON
    updated REAL NOT NULL,
    PRIMARY KEY (track_id, name)
);
CREATE TABLE IF NOT EXISTS timings (
    id INTEGER PRIMARY KEY,
    seconds REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


@dataclass(frozen=True)
class Lyrics:
    status: str
    text: str
    source: str


@dataclass(frozen=True)
class Wiki:
    article: str
    payload: dict[str, Any] | None
    fetched_at: float


class Cache:
    def __init__(self, path: str, now: float | None = None):
        # Used on Picard's main thread only, but Picard may disable the plugin (and close this) from a worker thread.
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self._drop_other_version()
        self.conn.executescript(_SCHEMA)
        self.conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
        )
        self.prune(now)
        self.conn.commit()

    def _drop_other_version(self) -> None:
        """Delete every table of a cache written under another SCHEMA_VERSION."""
        tables = [
            name for (name,) in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        if not tables:
            return
        version = None
        if "meta" in tables:
            row = self.conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            version = row[0] if row else None
        if version == str(SCHEMA_VERSION):
            return
        for name in tables:
            self.conn.execute(f'DROP TABLE "{name}"')
        self.conn.commit()
        self.conn.execute("VACUUM")

    def prune(self, now: float | None = None) -> None:
        """Delete everything older than MAX_AGE_DAYS, then the tracks left with nothing."""
        cutoff = (time.time() if now is None else now) - MAX_AGE_SECONDS
        for table, column in (("lyrics", "updated"), ("themes", "updated"), ("wiki", "fetched_at"), ("overrides", "updated")):
            self.conn.execute(f"DELETE FROM {table} WHERE {column} < ?", (cutoff,))
        self.conn.execute(
            "DELETE FROM tracks WHERE id NOT IN (SELECT track_id FROM lyrics UNION SELECT track_id FROM themes"
            " UNION SELECT track_id FROM wiki UNION SELECT track_id FROM overrides)"
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # --- Track identity ------------------------------------------------------

    def track_id(self, artist: str, title: str, duration: float | None, recording_id: str | None = None) -> int:
        """Find or create the cache entry for a track."""
        keys = artist_keys(artist)
        artist_key = keys[0] if keys else ""
        title_key = normalize_title(title)
        seconds = round(duration) if duration else None

        if recording_id:
            row = self.conn.execute("SELECT id FROM tracks WHERE recording_id = ?", (recording_id,)).fetchone()
            if row:
                return row[0]
            fallback = self._find_fallback(artist_key, title_key, seconds, unmatched_only=True)
            if fallback is not None:
                self.conn.execute("UPDATE tracks SET recording_id = ? WHERE id = ?", (recording_id, fallback))
                self.conn.commit()
                return fallback
        else:
            fallback = self._find_fallback(artist_key, title_key, seconds, unmatched_only=False)
            if fallback is not None:
                return fallback

        cur = self.conn.execute(
            "INSERT INTO tracks (recording_id, artist_key, title_key, duration) VALUES (?, ?, ?, ?)",
            (recording_id or None, artist_key, title_key, seconds),
        )
        self.conn.commit()
        return cur.lastrowid

    def _find_fallback(self, artist_key: str, title_key: str, seconds: int | None, unmatched_only: bool) -> int | None:
        sql = "SELECT id, duration FROM tracks WHERE artist_key = ? AND title_key = ?"
        if unmatched_only:
            sql += " AND recording_id IS NULL"
        for track_id, duration in self.conn.execute(sql, (artist_key, title_key)):
            if seconds is None or duration is None or abs(duration - seconds) <= DURATION_TOLERANCE:
                return track_id
        return None

    # --- Lyrics --------------------------------------------------------------

    def get_lyrics(self, track_id: int) -> Lyrics | None:
        row = self.conn.execute("SELECT status, text, source FROM lyrics WHERE track_id = ?", (track_id,)).fetchone()
        return Lyrics(*row) if row else None

    def set_lyrics(self, track_id: int, status: str, text: str, source: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO lyrics (track_id, status, text, source, updated) VALUES (?, ?, ?, ?, ?)",
            (track_id, status, text, source, time.time()),
        )
        self.conn.commit()

    def clear_lyrics(self, track_id: int) -> None:
        self.conn.execute("DELETE FROM lyrics WHERE track_id = ?", (track_id,))
        self.conn.commit()

    # --- Themes --------------------------------------------------------------

    def get_themes(self, track_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT result FROM themes WHERE track_id = ?", (track_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def set_themes(self, track_id: int, result: dict[str, Any], model: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO themes (track_id, result, model, updated) VALUES (?, ?, ?, ?)",
            (track_id, json.dumps(result), model, time.time()),
        )
        self.conn.commit()

    def clear_themes(self, track_id: int) -> None:
        self.conn.execute("DELETE FROM themes WHERE track_id = ?", (track_id,))
        self.conn.commit()

    # --- Wikipedia ----------------------------------------------------------

    def get_wiki(self, track_id: int) -> Wiki | None:
        row = self.conn.execute(
            "SELECT article, payload, fetched_at FROM wiki WHERE track_id = ?", (track_id,)
        ).fetchone()
        if not row:
            return None
        article, payload, fetched_at = row
        return Wiki(article, json.loads(payload) if payload is not None else None, fetched_at)

    def set_wiki(
        self,
        track_id: int,
        article: str,
        payload: dict[str, Any] | None,
        fetched_at: float | None = None,
    ) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO wiki (track_id, article, payload, fetched_at) VALUES (?, ?, ?, ?)",
            (track_id, article, json.dumps(payload) if payload is not None else None, time.time() if fetched_at is None else fetched_at),
        )
        self.conn.commit()

    def clear_wiki(self, track_id: int) -> None:
        self.conn.execute("DELETE FROM wiki WHERE track_id = ?", (track_id,))
        self.conn.commit()

    # --- Overrides -----------------------------------------------------------

    def get_overrides(self, track_id: int) -> dict[str, Any]:
        return {
            name: json.loads(value)
            for name, value in self.conn.execute(
                "SELECT name, value FROM overrides WHERE track_id = ?", (track_id,)
            )
        }

    def set_override(self, track_id: int, name: str, value: Any) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO overrides (track_id, name, value, updated) VALUES (?, ?, ?, ?)",
            (track_id, name, json.dumps(value), time.time()),
        )
        self.conn.commit()

    def clear_override(self, track_id: int, name: str) -> None:
        self.conn.execute("DELETE FROM overrides WHERE track_id = ? AND name = ?", (track_id, name))
        self.conn.commit()

    def clear_overrides(self, track_id: int) -> None:
        self.conn.execute("DELETE FROM overrides WHERE track_id = ?", (track_id,))
        self.conn.commit()

    # --- Timings, for run time estimates -------------------------------------

    def record_timing(self, seconds: float, keep: int = 500) -> None:
        self.conn.execute("INSERT INTO timings (seconds) VALUES (?)", (seconds,))
        self.conn.execute(
            "DELETE FROM timings WHERE id NOT IN (SELECT id FROM timings ORDER BY id DESC LIMIT ?)", (keep,)
        )
        self.conn.commit()

    def average_timing(self, default: float) -> float:
        row = self.conn.execute("SELECT AVG(seconds) FROM timings").fetchone()
        return row[0] if row and row[0] is not None else default
