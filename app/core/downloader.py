"""Tải video/audio bằng yt-dlp (+ ffmpeg nếu có để ghép luồng / xuất MP3)."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from .urls import watch_url
from .workers import Cancelled

log = logging.getLogger(__name__)

KINDS = {"video": "Video MP4", "m4a": "Audio M4A", "mp3": "Audio MP3"}


class DownloadError(RuntimeError):
    pass


@dataclass(frozen=True)
class DownloadJob:
    video_id: str
    title: str
    kind: str = "video"             # video | m4a | mp3
    height: int = 1080
    out_dir: str = ""
    ffmpeg: str | None = None       # đường dẫn ffmpeg; None = không có


def build_options(job: DownloadJob) -> tuple[dict, str | None]:
    """Trả về (yt-dlp options, cảnh báo nếu phải hạ cấp vì thiếu ffmpeg)."""
    if job.kind not in KINDS:
        raise DownloadError(f"Kiểu tải không hỗ trợ: {job.kind}")
    out = Path(job.out_dir).expanduser()
    opts: dict = {
        "outtmpl": str(out / "%(title).150B [%(id)s].%(ext)s"),
        "windowsfilenames": True, "quiet": True, "no_warnings": True, "noprogress": True,
        "continuedl": True, "retries": 5, "fragment_retries": 5, "concurrent_fragment_downloads": 4,
    }
    warning = None
    if job.ffmpeg:
        opts["ffmpeg_location"] = job.ffmpeg
    if job.kind == "video":
        if job.ffmpeg:
            opts["format"] = f"bv*[height<=?{job.height}][ext=mp4]+ba[ext=m4a]/bv*[height<=?{job.height}]+ba/b"
            opts["merge_output_format"] = "mp4"
        else:
            opts["format"] = f"b[height<=?{job.height}][ext=mp4]/b"
            warning = "Không có ffmpeg: chỉ tải được bản ghép sẵn (thường ≤ 360p)."
    elif job.kind == "m4a":
        opts["format"] = "ba[ext=m4a]/ba"
    else:  # mp3
        if not job.ffmpeg:
            raise DownloadError("Xuất MP3 cần ffmpeg. Cấu hình đường dẫn ffmpeg trong Cài đặt.")
        opts["format"] = "ba/b"
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                                   "preferredquality": "192"}]
    return opts, warning


def run_download(ctx, job: DownloadJob) -> str:
    """Chạy trên luồng nền. Báo tiến độ dạng dict qua ctx.progress. Trả về đường dẫn file."""
    import yt_dlp

    opts, warning = build_options(job)
    Path(opts["outtmpl"]).parent.mkdir(parents=True, exist_ok=True)
    if warning:
        ctx.progress({"status": "warning", "message": warning})
    final: dict[str, str] = {}

    def hook(d: dict) -> None:
        if ctx.cancelled:
            raise Cancelled()
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            ctx.progress({"status": "downloading", "percent": (done / total * 100) if total else 0.0,
                          "speed": d.get("speed") or 0, "eta": d.get("eta")})
        elif d.get("status") == "finished":
            final["file"] = d.get("filename", "")
            ctx.progress({"status": "processing"})

    def pp_hook(d: dict) -> None:
        if d.get("status") == "finished" and d.get("info_dict", {}).get("filepath"):
            final["file"] = d["info_dict"]["filepath"]

    opts["progress_hooks"] = [hook]
    opts["postprocessor_hooks"] = [pp_hook]
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([watch_url(job.video_id)])
    except Cancelled:
        raise
    except yt_dlp.utils.DownloadError as e:
        if ctx.cancelled:
            raise Cancelled() from e
        raise DownloadError(str(e).replace("ERROR: ", "")) from e
    return final.get("file", "")
