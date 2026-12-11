"""Tìm kiếm và đọc playlist qua thư viện yt-dlp (không cần API key của Google).

Các hàm ở đây chạy trên luồng nền (qua run_async) – nhận `ctx` làm tham số đầu.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

log = logging.getLogger(__name__)


class ExtractorError(RuntimeError):
    pass


@dataclass(frozen=True)
class VideoInfo:
    id: str
    title: str
    channel: str = ""
    duration: float = 0.0


def _ydl(extra: dict | None = None):
    try:
        import yt_dlp
    except ImportError as e:
        raise ExtractorError("Chưa cài yt-dlp: pip install yt-dlp") from e
    opts = {"quiet": True, "no_warnings": True, "skip_download": True,
            "extract_flat": "in_playlist", "noprogress": True, "socket_timeout": 15}
    opts.update(extra or {})
    return yt_dlp.YoutubeDL(opts)


def _entries(info: dict | None) -> list[VideoInfo]:
    out: list[VideoInfo] = []
    for e in (info or {}).get("entries") or []:
        if not e:
            continue
        vid = e.get("id")
        if not vid or len(vid) != 11:        # bỏ kênh/playlist lẫn trong kết quả
            continue
        out.append(VideoInfo(vid, e.get("title") or vid,
                             e.get("channel") or e.get("uploader") or "", float(e.get("duration") or 0)))
    return out


def _run(url: str, extra: dict | None = None) -> dict:
    import yt_dlp
    try:
        with _ydl(extra) as ydl:
            return ydl.extract_info(url, download=False) or {}
    except yt_dlp.utils.DownloadError as e:
        raise ExtractorError(str(e).replace("ERROR: ", "")) from e


def search(ctx, query: str, limit: int = 25) -> list[VideoInfo]:
    query = query.strip()
    if not query:
        return []
    ctx.check()
    return _entries(_run(f"ytsearch{limit}:{query}"))


def playlist(ctx, playlist_id: str, limit: int = 500) -> list[VideoInfo]:
    ctx.check()
    return _entries(_run(f"https://www.youtube.com/playlist?list={playlist_id}", {"playlistend": limit}))
