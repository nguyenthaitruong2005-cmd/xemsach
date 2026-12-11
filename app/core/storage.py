"""Lưu trạng thái cục bộ bằng SQLite (thư viện chuẩn, không cần server).

Chỉ dùng từ luồng chính (UI). Luồng nền trả dữ liệu về qua signal rồi mới ghi.
Lược đồ được nâng cấp theo `PRAGMA user_version`.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

QUEUE_PLAYLIST = "Hàng chờ"

_MIGRATIONS: list[str] = [
    # v1
    """
    CREATE TABLE videos(
        id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', channel TEXT NOT NULL DEFAULT '',
        duration REAL NOT NULL DEFAULT 0, updated_at INTEGER NOT NULL);
    CREATE TABLE history(
        video_id TEXT PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
        last_pos REAL NOT NULL DEFAULT 0, watched_at INTEGER NOT NULL, play_count INTEGER NOT NULL DEFAULT 1);
    CREATE INDEX idx_history_time ON history(watched_at DESC);
    CREATE TABLE playlists(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, created_at INTEGER NOT NULL);
    CREATE TABLE playlist_items(
        playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
        video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, PRIMARY KEY(playlist_id, video_id));
    CREATE TABLE bookmarks(
        id INTEGER PRIMARY KEY, video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
        t REAL NOT NULL, note TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL);
    CREATE INDEX idx_bookmarks_video ON bookmarks(video_id, t);
    CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE sb_cache(video_id TEXT PRIMARY KEY, payload TEXT NOT NULL, fetched_at INTEGER NOT NULL);
    """,
]


@dataclass(frozen=True)
class VideoRow:
    id: str
    title: str
    channel: str = ""
    duration: float = 0.0
    last_pos: float = 0.0
    watched_at: int = 0


@dataclass(frozen=True)
class Bookmark:
    id: int
    video_id: str
    t: float
    note: str
    title: str = ""


class StorageError(RuntimeError):
    pass


class Storage:
    def __init__(self, path: Path | str):
        try:
            self.db = sqlite3.connect(str(path), isolation_level=None)  # autocommit; dùng tx() khi cần
        except sqlite3.Error as e:
            raise StorageError(f"Không mở được cơ sở dữ liệu {path}: {e}") from e
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self._migrate()
        self.ensure_playlist(QUEUE_PLAYLIST)

    # ---------- hạ tầng ----------
    def _migrate(self) -> None:
        ver = self.db.execute("PRAGMA user_version").fetchone()[0]
        for i, script in enumerate(_MIGRATIONS[ver:], start=ver + 1):
            log.info("Nâng cấp CSDL lên v%d", i)
            try:
                self.db.executescript(f"BEGIN; {script}; PRAGMA user_version={i}; COMMIT;")
            except sqlite3.Error as e:
                if self.db.in_transaction:
                    self.db.execute("ROLLBACK")
                raise StorageError(f"Nâng cấp CSDL thất bại (v{i}): {e}") from e

    @contextmanager
    def tx(self):
        """Giao dịch tường minh (kết nối ở chế độ autocommit)."""
        self.db.execute("BEGIN")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            self.db.execute("COMMIT")

    def close(self) -> None:
        try:
            self.db.close()
        except sqlite3.Error:
            pass

    @staticmethod
    def _now() -> int:
        return int(time.time())

    # ---------- settings ----------
    def load_settings(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for r in self.db.execute("SELECT key, value FROM settings"):
            try:
                out[r["key"]] = json.loads(r["value"])
            except json.JSONDecodeError:
                log.warning("Bỏ qua cài đặt hỏng: %s", r["key"])
        return out

    def save_settings(self, data: dict[str, Any]) -> None:
        with self.tx():
            self.db.executemany("INSERT INTO settings(key, value) VALUES(?, ?) "
                                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                [(k, json.dumps(v, ensure_ascii=False)) for k, v in data.items()])

    # ---------- videos ----------
    def upsert_video(self, vid: str, title: str = "", channel: str = "", duration: float = 0) -> None:
        self.db.execute(
            "INSERT INTO videos(id, title, channel, duration, updated_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "title=CASE WHEN excluded.title<>'' THEN excluded.title ELSE videos.title END, "
            "channel=CASE WHEN excluded.channel<>'' THEN excluded.channel ELSE videos.channel END, "
            "duration=CASE WHEN excluded.duration>0 THEN excluded.duration ELSE videos.duration END, "
            "updated_at=excluded.updated_at",
            (vid, title or "", channel or "", float(duration or 0), self._now()))

    def video(self, vid: str) -> VideoRow | None:
        r = self.db.execute("SELECT v.*, COALESCE(h.last_pos,0) last_pos, COALESCE(h.watched_at,0) watched_at "
                            "FROM videos v LEFT JOIN history h ON h.video_id=v.id WHERE v.id=?", (vid,)).fetchone()
        return self._row(r) if r else None

    @staticmethod
    def _row(r: sqlite3.Row) -> VideoRow:
        return VideoRow(r["id"], r["title"] or r["id"], r["channel"], r["duration"], r["last_pos"], r["watched_at"])

    # ---------- history ----------
    def touch_history(self, vid: str) -> None:
        self.upsert_video(vid)
        self.db.execute("INSERT INTO history(video_id, last_pos, watched_at) VALUES(?, 0, ?) "
                        "ON CONFLICT(video_id) DO UPDATE SET watched_at=excluded.watched_at, "
                        "play_count=history.play_count+1", (vid, self._now()))

    def save_position(self, vid: str, pos: float, duration: float = 0) -> None:
        # Gần hết video thì coi như xem xong → lần sau phát lại từ đầu.
        if duration and pos > duration - 15:
            pos = 0
        self.db.execute("UPDATE history SET last_pos=? WHERE video_id=?", (max(0.0, pos), vid))

    def history(self, limit: int = 300) -> list[VideoRow]:
        rows = self.db.execute("SELECT v.*, h.last_pos, h.watched_at FROM history h JOIN videos v ON v.id=h.video_id "
                               "ORDER BY h.watched_at DESC LIMIT ?", (limit,))
        return [self._row(r) for r in rows]

    def clear_history(self) -> None:
        self.db.execute("DELETE FROM history")

    # ---------- playlists ----------
    def ensure_playlist(self, name: str) -> int:
        name = name.strip()
        if not name:
            raise StorageError("Tên danh sách không được để trống")
        self.db.execute("INSERT OR IGNORE INTO playlists(name, created_at) VALUES(?, ?)", (name, self._now()))
        return self.db.execute("SELECT id FROM playlists WHERE name=?", (name,)).fetchone()[0]

    def playlists(self) -> list[tuple[int, str]]:
        return [(r["id"], r["name"]) for r in self.db.execute("SELECT id, name FROM playlists ORDER BY id")]

    def delete_playlist(self, pid: int) -> None:
        name = self.db.execute("SELECT name FROM playlists WHERE id=?", (pid,)).fetchone()
        if name and name[0] == QUEUE_PLAYLIST:
            raise StorageError("Không thể xoá danh sách Hàng chờ")
        self.db.execute("DELETE FROM playlists WHERE id=?", (pid,))

    def playlist_items(self, pid: int) -> list[VideoRow]:
        rows = self.db.execute(
            "SELECT v.*, COALESCE(h.last_pos,0) last_pos, COALESCE(h.watched_at,0) watched_at "
            "FROM playlist_items p JOIN videos v ON v.id=p.video_id LEFT JOIN history h ON h.video_id=v.id "
            "WHERE p.playlist_id=? ORDER BY p.position", (pid,))
        return [self._row(r) for r in rows]

    def add_to_playlist(self, pid: int, videos: list[tuple[str, str]]) -> int:
        """videos: [(id, title)]. Bỏ qua video đã có. Trả về số video thêm mới."""
        added = 0
        with self.tx():
            pos = self.db.execute("SELECT COALESCE(MAX(position), -1) FROM playlist_items WHERE playlist_id=?",
                                  (pid,)).fetchone()[0]
            for vid, title in videos:
                self.upsert_video(vid, title)
                cur = self.db.execute("INSERT OR IGNORE INTO playlist_items VALUES(?,?,?)", (pid, vid, pos + 1))
                if cur.rowcount:
                    pos += 1
                    added += 1
        return added

    def remove_from_playlist(self, pid: int, vid: str) -> None:
        self.db.execute("DELETE FROM playlist_items WHERE playlist_id=? AND video_id=?", (pid, vid))

    def move_item(self, pid: int, vid: str, delta: int) -> None:
        ids = [r.id for r in self.playlist_items(pid)]
        if vid not in ids:
            return
        i = ids.index(vid)
        j = max(0, min(len(ids) - 1, i + delta))
        ids.insert(j, ids.pop(i))
        with self.tx():
            self.db.executemany("UPDATE playlist_items SET position=? WHERE playlist_id=? AND video_id=?",
                                [(n, pid, v) for n, v in enumerate(ids)])

    # ---------- bookmarks ----------
    def add_bookmark(self, vid: str, t: float, note: str) -> int:
        self.upsert_video(vid)
        cur = self.db.execute("INSERT INTO bookmarks(video_id, t, note, created_at) VALUES(?,?,?,?)",
                              (vid, max(0.0, t), note.strip(), self._now()))
        return int(cur.lastrowid)

    def bookmarks(self, vid: str | None = None) -> list[Bookmark]:
        sql = ("SELECT b.id, b.video_id, b.t, b.note, v.title FROM bookmarks b JOIN videos v ON v.id=b.video_id ")
        rows = (self.db.execute(sql + "WHERE b.video_id=? ORDER BY b.t", (vid,)) if vid
                else self.db.execute(sql + "ORDER BY b.created_at DESC"))
        return [Bookmark(r["id"], r["video_id"], r["t"], r["note"], r["title"] or r["video_id"]) for r in rows]

    def delete_bookmark(self, bid: int) -> None:
        self.db.execute("DELETE FROM bookmarks WHERE id=?", (bid,))

    # ---------- SponsorBlock cache ----------
    def sb_cache_get(self, vid: str, max_age: int = 6 * 3600) -> list[dict] | None:
        r = self.db.execute("SELECT payload, fetched_at FROM sb_cache WHERE video_id=?", (vid,)).fetchone()
        if not r or self._now() - r["fetched_at"] > max_age:
            return None
        try:
            return json.loads(r["payload"])
        except json.JSONDecodeError:
            return None

    def sb_cache_put(self, vid: str, payload: list[dict]) -> None:
        self.db.execute("INSERT INTO sb_cache VALUES(?,?,?) ON CONFLICT(video_id) DO UPDATE SET "
                        "payload=excluded.payload, fetched_at=excluded.fetched_at",
                        (vid, json.dumps(payload), self._now()))
