"""Chạy thử toàn bộ giao diện (offscreen) với trình phát giả – không cần libmpv/mạng."""
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.config import Settings  # noqa: E402
from app.core.sponsorblock import Segment  # noqa: E402
from app.core.storage import Storage  # noqa: E402
from app.ui import main_window as mw  # noqa: E402


class FakePlayer(QObject):
    timeChanged = Signal(float)
    durationChanged = Signal(float)
    pausedChanged = Signal(bool)
    titleChanged = Signal(str)
    ended = Signal()
    errorOccurred = Signal(str)
    loaded = Signal(str)

    def __init__(self, wid, settings, parent=None):
        super().__init__(parent)
        self.settings, self.video_id, self.position, self.duration = settings, None, 0.0, 600.0
        self.seeks, self.paused, self.audio_only, self.muted = [], False, False, False

    def load(self, vid, start=0, paused=False):
        self.video_id, self.position, self.paused = vid, start, paused

    def seek(self, t, relative=True, exact=False):
        self.position = self.position + t if relative else t
        self.seeks.append(self.position)

    def toggle_pause(self): self.paused = not self.paused
    def set_speed(self, v): self.settings.speed = max(0.25, min(3.0, v)); return self.settings.speed
    def set_volume(self, v): self.settings.volume = v; return v
    def set_muted(self, m): self.muted = m
    def set_audio_only(self, on): self.audio_only = on
    def set_quality(self, q): self.settings.quality = q
    def shutdown(self): pass


@pytest.fixture
def win(tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "MpvPlayer", FakePlayer)
    monkeypatch.setattr(mw.MainWindow, "_fetch_segments", lambda self, vid: None)
    app = QApplication.instance() or QApplication([])
    db = Storage(tmp_path / "ui.db")
    s = Settings(global_hotkeys=False, download_dir=str(tmp_path / "dl"))
    w = mw.MainWindow(db, s)
    w.show()
    app.processEvents()
    w._init_player()
    yield w, app
    w.close()
    db.close()


def test_play_skip_undo_bookmark_pip(win):
    w, app = win
    w.open_input("https://youtu.be/dQw4w9WgXcQ?t=5", play=True)
    p = w.player
    assert p.video_id == "dQw4w9WgXcQ" and p.position == 5

    seg = Segment("u1", "sponsor", 30, 60)
    w._apply_segments("dQw4w9WgXcQ", [seg])
    p.position = 31
    w._on_time(31)
    assert p.seeks[-1] == 60 and w.toast.isVisible()
    w.toast._clicked()                               # Hoàn tác
    assert p.seeks[-1] == 30
    w._on_time(30.2)
    assert p.seeks[-1] == 30                         # không bị bỏ qua lại

    w.add_bookmark("điểm hay")
    assert w.bookmark_panel.list.count() == 1

    w.step_speed(1)
    assert w.s.speed == 1.25
    w.controls.audio.toggle()
    assert p.audio_only

    w._toggle_pip()
    app.processEvents()
    assert w.pip.active and not w.tabs.isVisible()
    w.pip.set_opacity(0.6)
    w._toggle_pip()
    app.processEvents()
    assert not w.pip.active and w.tabs.isVisible()


def test_queue_navigation_and_history(win):
    w, _ = win
    w.play_queue(["aaaaaaaaaaa", "bbbbbbbbbbb"], 0)
    w._on_ended()
    assert w.player.video_id == "bbbbbbbbbbb"
    w.history_panel.refresh()
    assert w.history_panel.list.count() == 2
    w.enqueue(["ccccccccccc"])
    w.playlist_panel.refresh_items()
    assert "ccccccccccc" in w.playlist_panel.list.ids()


def test_run_async_round_trip(win):
    _, app = win
    from app.core.workers import run_async
    got = {}
    run_async(lambda ctx, x: x * 2, 21, on_done=lambda v: got.setdefault("v", v))
    run_async(lambda ctx: 1 / 0, on_error=lambda m: got.setdefault("e", m))
    import time
    for _ in range(100):
        app.processEvents()
        if len(got) == 2:
            break
        time.sleep(0.02)
    assert got["v"] == 42 and "division" in got["e"]


def test_settings_dialog_builds(win):
    w, _ = win
    from app.ui.dialogs import SettingsDialog
    d = SettingsDialog(w.s, w)
    d.sb_checks["filler"].setChecked(True)
    assert "filler" in d.apply().sb_categories
