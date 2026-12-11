"""SponsorBlock: lấy các đoạn tài trợ/intro/outro… và quyết định khi nào bỏ qua.

- Gọi API bằng *tiền tố SHA-256* của video ID (4 ký tự) để server không biết bạn xem video nào.
- `SegmentSkipper` là logic thuần (không phụ thuộc Qt/mpv) nên kiểm thử được độc lập.
"""
from __future__ import annotations

import hashlib
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass

log = logging.getLogger(__name__)

CATEGORY_LABELS: dict[str, str] = {
    "sponsor": "Tài trợ",
    "selfpromo": "Tự quảng bá",
    "interaction": "Nhắc like/đăng ký",
    "intro": "Intro",
    "outro": "Outro / màn hình kết",
    "preview": "Đoạn xem trước",
    "filler": "Lan man / ngoài lề",
    "music_offtopic": "Đoạn không phải nhạc",
}


@dataclass(frozen=True)
class Segment:
    uuid: str
    category: str
    start: float
    end: float
    action: str = "skip"            # "skip" | "mute"

    @property
    def label(self) -> str:
        return CATEGORY_LABELS.get(self.category, self.category)


class SponsorBlockError(RuntimeError):
    pass


class SponsorBlockClient:
    def __init__(self, server: str = "https://sponsor.ajay.app", timeout: float = 6.0):
        self.server = server.rstrip("/")
        self.timeout = timeout

    def fetch(self, video_id: str, categories: list[str]) -> list[Segment]:
        """Chạy trên luồng nền. Không có dữ liệu → []. Lỗi mạng → SponsorBlockError."""
        if not categories:
            return []
        prefix = hashlib.sha256(video_id.encode()).hexdigest()[:4]
        query = urllib.parse.urlencode({
            "categories": json.dumps(categories),
            "actionTypes": json.dumps(["skip", "mute"]),
        })
        url = f"{self.server}/api/skipSegments/{prefix}?{query}"
        req = urllib.request.Request(url, headers={"User-Agent": "XemSach/1.0 (desktop)"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:          # không có đoạn nào cho tiền tố này
                return []
            raise SponsorBlockError(f"SponsorBlock trả lỗi HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SponsorBlockError(f"Không kết nối được SponsorBlock: {e}") from e
        except json.JSONDecodeError as e:
            raise SponsorBlockError("Dữ liệu SponsorBlock không hợp lệ") from e
        return parse_response(data, video_id)


def parse_response(data: object, video_id: str) -> list[Segment]:
    out: list[Segment] = []
    if not isinstance(data, list):
        return out
    for item in data:
        if not isinstance(item, dict) or item.get("videoID") != video_id:
            continue
        for s in item.get("segments", []):
            try:
                start, end = (float(x) for x in s["segment"])
                if end - start < 0.5:
                    continue
                out.append(Segment(str(s.get("UUID", f"{start}-{end}")), str(s["category"]),
                                   start, end, str(s.get("actionType", "skip"))))
            except (KeyError, TypeError, ValueError):
                log.debug("Bỏ qua đoạn SponsorBlock lỗi: %r", s)
    out.sort(key=lambda x: x.start)
    return out


def to_cache(segments: list[Segment]) -> list[dict]:
    return [asdict(s) for s in segments]


def from_cache(payload: list[dict]) -> list[Segment]:
    try:
        return [Segment(**d) for d in payload]
    except TypeError:
        return []


class SegmentSkipper:
    """Quyết định bỏ qua / tắt tiếng theo thời điểm phát.

    Quy tắc:
    - Mỗi đoạn chỉ tự bỏ qua một lần cho tới khi người dùng tua về trước đoạn đó.
    - Đoạn đã bấm "Hoàn tác" sẽ không bị bỏ qua lại trong lần xem này.
    - Không nhảy nếu chỉ còn < 0.4 s tới cuối đoạn (tránh giật).
    """
    SEEK_JUMP = 1.5      # chênh lệch thời gian coi là người dùng tự tua

    def __init__(self, segments: list[Segment] | None = None, enabled: set[str] | None = None):
        self.enabled: set[str] = set(enabled or ())
        self.reset(segments or [])

    def reset(self, segments: list[Segment]) -> None:
        self.segments = sorted(segments, key=lambda s: s.start)
        self._handled: set[str] = set()
        self._undone: set[str] = set()
        self._last_t: float | None = None

    def _active(self, s: Segment) -> bool:
        return s.category in self.enabled

    def check(self, t: float) -> Segment | None:
        """Gọi định kỳ với thời điểm hiện tại. Trả về đoạn cần nhảy qua (nhảy tới seg.end)."""
        if self._last_t is not None and abs(t - self._last_t) > self.SEEK_JUMP:
            self._rearm(t)
        self._last_t = t
        for s in self.segments:
            if s.start > t:
                break
            if (s.action == "skip" and self._active(s) and s.uuid not in self._handled
                    and s.uuid not in self._undone and t < s.end - 0.4):
                self._handled.add(s.uuid)
                self._last_t = s.end
                return s
        return None

    def should_mute(self, t: float) -> bool:
        return any(s.action == "mute" and self._active(s) and s.uuid not in self._undone
                   and s.start <= t < s.end for s in self.segments)

    def undo(self, seg: Segment) -> None:
        self._undone.add(seg.uuid)
        self._last_t = seg.start

    def _rearm(self, t: float) -> None:
        by_id = {s.uuid: s for s in self.segments}
        self._handled = {u for u in self._handled if u in by_id and by_id[u].start <= t}

    def next_upcoming(self, t: float) -> Segment | None:
        return next((s for s in self.segments if s.start > t and self._active(s)), None)
