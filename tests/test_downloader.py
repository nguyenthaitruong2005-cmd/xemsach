import pytest

from app.core.downloader import DownloadError, DownloadJob, build_options


def test_video_with_and_without_ffmpeg(tmp_path):
    opts, warn = build_options(DownloadJob("x" * 11, "t", "video", 720, str(tmp_path), "ffmpeg"))
    assert "height<=?720" in opts["format"] and opts["merge_output_format"] == "mp4" and warn is None
    opts, warn = build_options(DownloadJob("x" * 11, "t", "video", 720, str(tmp_path), None))
    assert warn and "merge_output_format" not in opts


def test_mp3_requires_ffmpeg(tmp_path):
    with pytest.raises(DownloadError):
        build_options(DownloadJob("x" * 11, "t", "mp3", 0, str(tmp_path), None))
    opts, _ = build_options(DownloadJob("x" * 11, "t", "mp3", 0, str(tmp_path), "/usr/bin/ffmpeg"))
    assert opts["postprocessors"][0]["preferredcodec"] == "mp3"
