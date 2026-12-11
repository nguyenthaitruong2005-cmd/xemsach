"""Nhận diện link YouTube: video, Shorts, live, youtu.be, playlist và mốc thời gian ?t=."""
from __future__ import annotations

import re
from dataclasses import dataclass

_ID = r"[A-Za-z0-9_-]{11}"
_VIDEO_PATTERNS = [
    re.compile(rf"(?:youtube\.com|youtube-nocookie\.com|music\.youtube\.com)/(?:watch\?(?:.*&)?v=|embed/|shorts/|live/|v/)({_ID})"),
    re.compile(rf"youtu\.be/({_ID})"),
]
_LIST = re.compile(r"[?&]list=([A-Za-z0-9_-]{10,})")
_TIME = re.compile(r"[?&#](?:t|start)=((?:\d+h)?(?:\d+m)?(?:\d+s?)?)")
_BARE_ID = re.compile(rf"^{_ID}$")


@dataclass(frozen=True)
class ParsedInput:
    video_id: str | None = None
    playlist_id: str | None = None
    start: float = 0.0
    query: str | None = None      # không phải link → từ khoá tìm kiếm


def parse_time(token: str) -> float:
    if not token:
        return 0.0
    if token.isdigit():
        return float(token)
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?", token)
    if not m:
        return 0.0
    h, mi, s = (int(x) if x else 0 for x in m.groups())
    return float(h * 3600 + mi * 60 + s)


def parse_input(text: str) -> ParsedInput:
    text = (text or "").strip()
    if not text:
        return ParsedInput()
    if _BARE_ID.match(text) and not text.isalpha():
        return ParsedInput(video_id=text)
    vid = None
    for pat in _VIDEO_PATTERNS:
        m = pat.search(text)
        if m:
            vid = m.group(1)
            break
    lm = _LIST.search(text)
    tm = _TIME.search(text)
    if not vid and not lm:
        return ParsedInput(query=text)
    return ParsedInput(video_id=vid, playlist_id=lm.group(1) if lm else None,
                       start=parse_time(tm.group(1)) if tm else 0.0)


def watch_url(video_id: str, start: float = 0) -> str:
    url = f"https://www.youtube.com/watch?v={video_id}"
    return f"{url}&t={int(start)}s" if start >= 1 else url


def fmt_time(seconds: float | None) -> str:
    s = max(0, int(seconds or 0))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
