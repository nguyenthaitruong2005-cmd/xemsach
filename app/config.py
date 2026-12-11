"""Đường dẫn ứng dụng, cấu hình người dùng và tìm các công cụ ngoài (libmpv, yt-dlp, ffmpeg)."""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

APP_NAME = "XemSach"
APP_VERSION = "1.0.0"

SPEED_MIN, SPEED_MAX, SPEED_STEP = 0.25, 3.0, 0.25
QUALITIES = (2160, 1440, 1080, 720, 480, 360)


def app_dir() -> Path:
    """Thư mục chứa mã/bản build (PyInstaller giải nén vào sys._MEIPASS)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def bin_dir() -> Path:
    """Nơi đặt libmpv-2.dll, yt-dlp.exe, ffmpeg.exe đi kèm (tuỳ chọn)."""
    return app_dir() / "bin"


def data_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    path = base / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_download_dir() -> str:
    d = Path.home() / "Downloads" / APP_NAME
    return str(d)


def prepare_native_libs() -> None:
    """Cho Python tìm thấy libmpv-2.dll trong ./bin trước khi `import mpv`."""
    b = bin_dir()
    if b.is_dir():
        os.environ["PATH"] = str(b) + os.pathsep + os.environ.get("PATH", "")
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(str(b))
            except OSError:
                pass


def find_tool(name: str, configured: str = "") -> str | None:
    """Ưu tiên đường dẫn người dùng cấu hình → ./bin → PATH."""
    if configured:
        p = Path(configured)
        return str(p) if p.is_file() else None
    exe = name + (".exe" if os.name == "nt" else "")
    local = bin_dir() / exe
    if local.is_file():
        return str(local)
    return shutil.which(name)


SB_DEFAULT = ["sponsor", "selfpromo", "interaction", "intro", "outro", "filler", "music_offtopic"]


@dataclass
class Settings:
    quality: int = 1080
    audio_only: bool = False
    hwdec: str = "auto-safe"          # giải mã phần cứng: giảm CPU đáng kể
    volume: int = 80
    speed: float = 1.0
    resume_playback: bool = True

    sb_enabled: bool = True
    sb_categories: list[str] = field(default_factory=lambda: list(SB_DEFAULT))
    sb_server: str = "https://sponsor.ajay.app"

    download_dir: str = field(default_factory=default_download_dir)
    ffmpeg_path: str = ""
    ytdlp_path: str = ""

    global_hotkeys: bool = True
    pip_opacity: float = 1.0
    pip_geometry: list[int] = field(default_factory=list)   # [x, y, w, h]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Settings":
        known = {f.name for f in fields(cls)}
        s = cls(**{k: v for k, v in data.items() if k in known})
        s.speed = clamp_speed(s.speed)
        s.volume = max(0, min(130, int(s.volume)))
        s.pip_opacity = max(0.3, min(1.0, float(s.pip_opacity)))
        if s.quality not in QUALITIES:
            s.quality = 1080
        return s

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def clamp_speed(v: float) -> float:
    return round(max(SPEED_MIN, min(SPEED_MAX, float(v))) / SPEED_STEP) * SPEED_STEP
