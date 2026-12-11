"""Trình phát dựa trên libmpv (python-mpv).

Vì sao không có quảng cáo: mpv dùng `ytdl_hook` → gọi yt-dlp để lấy URL luồng
video/audio gốc trên googlevideo.com rồi tự giải mã. Trình phát web của YouTube
(nơi chèn pre-roll/mid-roll/banner/pop-up) không bao giờ được tải.
Quảng cáo *đọc trong nội dung video* (tài trợ) thì xử lý bằng SponsorBlock.

Luồng: callback của mpv chạy trên luồng sự kiện của mpv → chỉ emit Qt Signal
(thread-safe, tự xếp hàng sang luồng UI). Không chạm widget ở đây.
"""
from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QObject, Signal

from ..config import Settings, clamp_speed, find_tool
from .urls import watch_url

log = logging.getLogger(__name__)


class PlayerUnavailable(RuntimeError):
    pass


def video_format(height: int) -> str:
    # Giới hạn độ phân giải; ưu tiên codec giải mã phần cứng phổ biến để giảm CPU.
    return (f"bv*[height<=?{height}][vcodec^=avc1]+ba/bv*[height<=?{height}]+ba/"
            f"b[height<=?{height}]/b")


AUDIO_FORMAT = "ba[ext=m4a]/ba/b"


class MpvPlayer(QObject):
    timeChanged = Signal(float)
    durationChanged = Signal(float)
    pausedChanged = Signal(bool)
    titleChanged = Signal(str)
    ended = Signal()
    errorOccurred = Signal(str)
    loaded = Signal(str)          # video_id đã bắt đầu phát

    def __init__(self, wid: int, settings: Settings, parent: QObject | None = None):
        super().__init__(parent)
        self.settings = settings
        try:
            import mpv  # noqa: WPS433 – import muộn để báo lỗi thân thiện
        except OSError as e:
            raise PlayerUnavailable(
                "Không tìm thấy libmpv. Hãy đặt libmpv-2.dll vào thư mục bin/ (xem README).") from e
        self._mpv_mod = mpv

        ytdlp = find_tool("yt-dlp", settings.ytdlp_path)
        if not ytdlp:
            raise PlayerUnavailable("Không tìm thấy yt-dlp. Cài bằng `pip install yt-dlp` hoặc đặt yt-dlp.exe vào bin/.")

        self._video_id: str | None = None
        self._pos = 0.0
        self._duration = 0.0
        self._last_emit = -1.0
        self._audio_only = settings.audio_only
        self._last_error = ""

        try:
            self._mpv = mpv.MPV(
                wid=str(int(wid)),
                log_handler=self._on_log, loglevel="warn",
                ytdl=True, ytdl_format=self._format(),
                script_opts=f"ytdl_hook-ytdl_path={ytdlp}",
                hwdec=settings.hwdec,
                vo="gpu", keep_open="yes", idle="yes", force_window="yes",
                osc=False, osd_level=1, input_default_bindings=False, input_vo_keyboard=False,
                # Giới hạn bộ đệm → RAM thấp mà vẫn tua mượt.
                cache="yes", demuxer_max_bytes="48MiB", demuxer_max_back_bytes="16MiB",
                volume=settings.volume, speed=settings.speed,
                audio_client_name="XemSach", title="XemSach",
            )
        except Exception as e:  # mpv.Error / OSError…
            raise PlayerUnavailable(f"Không khởi tạo được mpv: {e}") from e

        # mpv ≥ 0.37: cho chuột đi xuyên cửa sổ video tới widget Qt bên dưới
        # (để nhấp đúp/kéo cửa sổ PiP hoạt động). Bản cũ hơn thì bỏ qua.
        self._set("input-cursor-passthrough", True, quiet=True)

        for name, fn in (("time-pos", self._on_time), ("duration", self._on_duration),
                         ("pause", self._on_pause), ("media-title", self._on_title),
                         ("eof-reached", self._on_eof)):
            self._mpv.observe_property(name, fn)

    # ---------- callbacks (luồng mpv) ----------
    def _on_time(self, _n: str, v: Any) -> None:
        if v is None:
            return
        self._pos = float(v)
        if abs(self._pos - self._last_emit) >= 0.2:      # ~5 lần/giây là đủ, đỡ tốn CPU
            self._last_emit = self._pos
            self.timeChanged.emit(self._pos)

    def _on_duration(self, _n, v) -> None:
        self._duration = float(v or 0)
        self.durationChanged.emit(self._duration)

    def _on_pause(self, _n, v) -> None:
        self.pausedChanged.emit(bool(v))

    def _on_title(self, _n, v) -> None:
        if v and not str(v).startswith("watch?v="):
            self.titleChanged.emit(str(v))
        if v and self._video_id:
            self.loaded.emit(self._video_id)

    def _on_eof(self, _n, v) -> None:
        if v:
            self.ended.emit()

    def _on_log(self, level: str, component: str, text: str) -> None:
        text = (text or "").strip()
        if level in ("error", "fatal"):
            log.error("mpv[%s] %s", component, text)
            msg = self._humanize_error(component, text)
            if msg and msg != self._last_error:
                self._last_error = msg
                self.errorOccurred.emit(msg)
        elif level == "warn":
            log.debug("mpv[%s] %s", component, text)

    @staticmethod
    def _humanize_error(component: str, text: str) -> str:
        t = text.lower()
        if "sign in to confirm" in t or "age" in t and "restricted" in t:
            return "Video yêu cầu đăng nhập/xác minh tuổi – cấu hình cookies cho yt-dlp (xem README)."
        if "private video" in t or "video unavailable" in t:
            return "Video không khả dụng hoặc ở chế độ riêng tư."
        if "ytdl" in component or "youtube-dl" in t or "yt-dlp" in t:
            return "yt-dlp không lấy được luồng video – thử cập nhật: yt-dlp -U"
        if "failed to open" in t or "loading failed" in t:
            return "Không mở được video."
        return ""

    # ---------- tiện ích ----------
    def _set(self, prop: str, value: Any, quiet: bool = False) -> bool:
        try:
            self._mpv[prop] = value
            return True
        except Exception as e:
            (log.debug if quiet else log.warning)("Không đặt được %s=%r: %s", prop, value, e)
            return False

    def _format(self) -> str:
        return AUDIO_FORMAT if self._audio_only else video_format(self.settings.quality)

    # ---------- API công khai (luồng UI) ----------
    @property
    def video_id(self) -> str | None:
        return self._video_id

    @property
    def position(self) -> float:
        return self._pos

    @property
    def duration(self) -> float:
        return self._duration

    @property
    def paused(self) -> bool:
        try:
            return bool(self._mpv.pause)
        except Exception:
            return True

    @property
    def audio_only(self) -> bool:
        return self._audio_only

    def load(self, video_id: str, start: float = 0.0, paused: bool = False) -> None:
        self._video_id = video_id
        self._pos, self._duration, self._last_emit, self._last_error = start, 0.0, -1.0, ""
        self._set("ytdl-format", self._format())
        self._set("vid", "no" if self._audio_only else "auto")
        try:
            self._mpv.loadfile(watch_url(video_id), start=f"{max(0.0, start):.2f}")
            self._mpv.pause = paused
        except Exception as e:
            self.errorOccurred.emit(f"Không phát được video: {e}")

    def toggle_pause(self) -> None:
        self._set("pause", not self.paused)

    def set_paused(self, paused: bool) -> None:
        self._set("pause", paused)

    def seek(self, seconds: float, relative: bool = True, exact: bool = False) -> None:
        if not self._video_id:
            return
        try:
            self._mpv.seek(seconds, reference="relative" if relative else "absolute",
                           precision="exact" if exact else "keyframes")
        except Exception as e:
            log.debug("seek lỗi: %s", e)

    def set_speed(self, value: float) -> float:
        v = clamp_speed(value)
        self._set("speed", v)
        self.settings.speed = v
        return v

    def set_volume(self, value: int) -> int:
        v = max(0, min(130, int(value)))
        self._set("volume", v)
        self.settings.volume = v
        return v

    @property
    def muted(self) -> bool:
        try:
            return bool(self._mpv.mute)
        except Exception:
            return False

    def set_muted(self, muted: bool) -> None:
        self._set("mute", muted)

    def set_audio_only(self, enabled: bool) -> None:
        """Chỉ nghe: tải lại bằng luồng audio để tiết kiệm băng thông, giữ nguyên vị trí."""
        if enabled == self._audio_only:
            return
        self._audio_only = enabled
        self.settings.audio_only = enabled
        if self._video_id:
            self.load(self._video_id, self._pos, paused=self.paused)

    def set_quality(self, height: int) -> None:
        self.settings.quality = height
        if self._video_id and not self._audio_only:
            self.load(self._video_id, self._pos, paused=self.paused)

    def stop(self) -> None:
        self._video_id = None
        try:
            self._mpv.command("stop")
        except Exception:
            pass

    def shutdown(self) -> None:
        try:
            self._mpv.terminate()
        except Exception as e:
            log.debug("terminate: %s", e)
