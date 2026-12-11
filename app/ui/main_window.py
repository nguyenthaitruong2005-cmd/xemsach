"""Cửa sổ chính – điều phối Player, SponsorBlock, Storage, PiP, phím tắt, tải xuống."""
from __future__ import annotations

import logging
from functools import partial

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton,
                               QSplitter, QTabWidget, QVBoxLayout, QWidget)

from ..config import QUALITIES, SPEED_STEP, Settings, find_tool
from ..core import extractor
from ..core.downloader import KINDS, DownloadJob, run_download
from ..core.hotkeys import GlobalHotkeys
from ..core.player import MpvPlayer, PlayerUnavailable
from ..core.sponsorblock import SegmentSkipper, SponsorBlockClient, from_cache, to_cache
from ..core.storage import QUEUE_PLAYLIST, Storage
from ..core.urls import fmt_time, parse_input, watch_url
from ..core.workers import run_async
from .dialogs import SettingsDialog
from .panels import BookmarkPanel, DownloadPanel, HistoryPanel, PlaylistPanel, SearchPanel
from .pip import CORNERS, PRESET_SIZES, PipController
from .widgets import ControlBar, Toast, VideoSurface

log = logging.getLogger(__name__)
SPEED_PRESETS = (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)


class MainWindow(QMainWindow):
    def __init__(self, storage: Storage, settings: Settings):
        super().__init__()
        self.db = storage
        self.s = settings
        self.player: MpvPlayer | None = None
        self.hotkeys: GlobalHotkeys | None = None
        self.queue: list[str] = []
        self.qidx = -1
        self.skipper = SegmentSkipper(enabled=set(settings.sb_categories))
        self.sb = SponsorBlockClient(settings.sb_server)
        self._sb_muted = False
        self._last_saved = 0.0
        self._title = ""
        self._downloads: dict[int, object] = {}
        self._dl_seq = 0
        self._search_task = None

        self.setWindowTitle("Xem Sạch")
        self.setMinimumSize(760, 480)
        self.resize(1280, 760)
        self._build_ui()
        self._build_shortcuts()
        self.pip = PipController(self, self._set_pip_chrome, settings.pip_opacity, settings.pip_geometry)
        QTimer.singleShot(0, self._init_player)        # cần HWND thật → đợi cửa sổ hiện

    # ================= dựng giao diện =================
    def _build_ui(self) -> None:
        self.url = QLineEdit()
        self.url.setPlaceholderText("Dán link YouTube (video, Shorts, playlist) hoặc gõ từ khoá để tìm…  (Ctrl+L)")
        self.url.returnPressed.connect(lambda: self.open_input(self.url.text(), play=True))
        go = QPushButton("Phát")
        go.setObjectName("Primary")
        go.clicked.connect(lambda: self.open_input(self.url.text(), play=True))
        add = QPushButton("+ Hàng chờ")
        add.clicked.connect(lambda: self.open_input(self.url.text(), play=False))
        gear = QPushButton("⚙")
        gear.setToolTip("Cài đặt")
        gear.clicked.connect(self.open_settings)
        self.topbar = QWidget()
        self.topbar.setObjectName("TopBar")
        tb = QHBoxLayout(self.topbar)
        tb.setContentsMargins(12, 8, 12, 8)
        brand = QLabel("Xem <b>Sạch</b>")
        brand.setObjectName("Brand")
        tb.addWidget(brand)
        tb.addWidget(self.url, 1)
        for w in (go, add, gear):
            tb.addWidget(w)

        self.surface = VideoSurface()
        self.surface.doubleClicked.connect(self.toggle_fullscreen)
        self.surface.clicked.connect(lambda: self.player and self.player.toggle_pause())
        self.surface.wheel.connect(lambda d: self.change_volume(5 * d))
        self.surface.contextMenu.connect(self._surface_menu)
        self.title = QLabel("Chưa có video")
        self.title.setObjectName("Title")
        self.title.setWordWrap(True)
        self.controls = ControlBar()
        self._wire_controls()

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)
        lv.addWidget(self.surface, 1)
        lv.addWidget(self.controls)
        lv.addWidget(self.title)

        menu = self._video_menu
        self.search_panel = SearchPanel(menu)
        self.search_panel.list.activatedVideo.connect(
            lambda _v, row: self.play_queue(self.search_panel.list.ids(), row))
        self.playlist_panel = PlaylistPanel(self.db, menu)
        self.playlist_panel.playRequested.connect(self.play_queue)
        self.history_panel = HistoryPanel(self.db, menu)
        self.history_panel.list.activatedVideo.connect(lambda vid, _r: self.play_video(vid))
        self.bookmark_panel = BookmarkPanel(self.db)
        self.bookmark_panel.jumpRequested.connect(self._jump_bookmark)
        self.bookmark_panel.addRequested.connect(self.add_bookmark)
        self.download_panel = DownloadPanel()
        self.download_panel.set_dir(self.s.download_dir)
        self.download_panel.cancelRequested.connect(self._cancel_download)

        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.addTab(self.search_panel, "Tìm")
        self.tabs.addTab(self.playlist_panel, "Danh sách")
        self.tabs.addTab(self.history_panel, "Lịch sử")
        self.tabs.addTab(self.bookmark_panel, "Mốc")
        self.tabs.addTab(self.download_panel, "Tải")
        self.tabs.setCurrentIndex(1)
        self.tabs.currentChanged.connect(self._tab_changed)

        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(left)
        self.split.addWidget(self.tabs)
        self.split.setStretchFactor(0, 1)
        self.split.setSizes([900, 380])
        self.split.setChildrenCollapsible(False)

        root = QWidget()
        rv = QVBoxLayout(root)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        rv.addWidget(self.topbar)
        rv.addWidget(self.split, 1)
        self.setCentralWidget(root)
        self.toast = Toast(self.surface)

    def _wire_controls(self) -> None:
        c = self.controls
        c.play.clicked.connect(lambda: self.player and self.player.toggle_pause())
        c.back.clicked.connect(lambda: self.seek(-10))
        c.fwd.clicked.connect(lambda: self.seek(10))
        c.prev.clicked.connect(self.prev)
        c.next.clicked.connect(self.next)
        c.seekRequested.connect(lambda t: self.player and self.player.seek(t, relative=False, exact=True))
        c.mute.toggled.connect(lambda on: self.player and self.player.set_muted(on))
        c.volume.setValue(self.s.volume)
        c.volume.valueChanged.connect(lambda v: self.player and self.player.set_volume(v))
        c.audio.setChecked(self.s.audio_only)
        c.audio.toggled.connect(self.set_audio_only)
        c.pip.toggled.connect(lambda on: self.pip.enter() if on else self.pip.exit())
        c.fullscreen.clicked.connect(self.toggle_fullscreen)
        c.bookmark.clicked.connect(lambda: self.add_bookmark(""))

        sm = QMenu(self)
        for v in SPEED_PRESETS:
            sm.addAction(f"{v:g}×", partial(self.set_speed, v))
        c.speed.setMenu(sm)
        c.speed.setText(f"{self.s.speed:.2f}×")

        qm = QMenu(self)
        for q in QUALITIES:
            qm.addAction(f"{q}p", partial(self.set_quality, q))
        c.quality.setMenu(qm)
        c.quality.setText(f"{self.s.quality}p")

        dm = QMenu(self)
        for q in (2160, 1080, 720, 480):
            dm.addAction(f"Video MP4 {q}p", partial(self.start_download, None, "video", q))
        dm.addSeparator()
        dm.addAction("Audio M4A (nhanh, không chuyển đổi)", partial(self.start_download, None, "m4a", 0))
        dm.addAction("Audio MP3 192kbps (cần ffmpeg)", partial(self.start_download, None, "mp3", 0))
        c.download.setMenu(dm)

    def _build_shortcuts(self) -> None:
        keys = {
            "Space": self.toggle_pause, "K": self.toggle_pause,
            "J": partial(self.seek, -10), "L": partial(self.seek, 10),
            "Left": partial(self.seek, -5), "Right": partial(self.seek, 5),
            "Up": partial(self.change_volume, 5), "Down": partial(self.change_volume, -5),
            ">": partial(self.step_speed, 1), "<": partial(self.step_speed, -1),
            "M": self.toggle_mute, "P": self._toggle_pip,
            "F": self.toggle_fullscreen, "A": lambda: self.controls.audio.toggle(),
            "B": lambda: self.add_bookmark(""), "N": self.next, "Shift+N": self.prev,
            "Escape": self._escape, "Ctrl+L": lambda: (self.url.setFocus(), self.url.selectAll()),
            "Ctrl+,": self.open_settings,
        }
        for i in range(10):
            keys[str(i)] = partial(self.seek_percent, i * 10)
        for seq, fn in keys.items():
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(fn)

    # ================= khởi tạo player & phím toàn cục =================
    def _init_player(self) -> None:
        try:
            self.player = MpvPlayer(int(self.surface.winId()), self.s, self)
        except PlayerUnavailable as e:
            log.error("%s", e)
            self.title.setText(f"⚠ {e}")
            QMessageBox.critical(self, "Không khởi động được trình phát", str(e))
            return
        p = self.player
        p.timeChanged.connect(self._on_time)
        p.durationChanged.connect(self.controls.set_duration)
        p.pausedChanged.connect(self.controls.set_paused)
        p.titleChanged.connect(self._on_title)
        p.ended.connect(self._on_ended)
        p.errorOccurred.connect(lambda m: self.toast.show_message("⚠ " + m, ms=7000))

        if self.s.global_hotkeys:
            self.hotkeys = GlobalHotkeys(int(self.winId()), self)
            if self.hotkeys.supported:
                self.hotkeys.triggered.connect(self._on_global_hotkey)
                failed = self.hotkeys.register_all()
                if failed:
                    self.toast.show_message("Một số phím tắt toàn cục đang bị app khác dùng: " + ", ".join(failed))

        # Tiếp tục video cuối cùng (ở trạng thái tạm dừng).
        hist = self.db.history(1)
        if hist:
            self.play_video(hist[0].id, paused=True)

    def nativeEvent(self, event_type, message):
        et = bytes(event_type.data()) if hasattr(event_type, "data") else bytes(event_type)
        if self.hotkeys and self.hotkeys.handle_native(et, message):
            return True, 0
        return super().nativeEvent(event_type, message)

    def _on_global_hotkey(self, action: str) -> None:
        {
            "play_pause": self.toggle_pause, "next": self.next, "prev": self.prev,
            "seek_back_10": partial(self.seek, -10), "seek_fwd_10": partial(self.seek, 10),
            "speed_up": partial(self.step_speed, 1), "speed_down": partial(self.step_speed, -1),
            "toggle_pip": self._toggle_pip, "mute": self.toggle_mute,
        }.get(action, lambda: None)()

    # ================= mở / phát =================
    def open_input(self, text: str, play: bool) -> None:
        r = parse_input(text)
        if r.query:
            self.search(r.query)
            return
        if r.playlist_id and not r.video_id:
            self._load_playlist(r.playlist_id, play)
        elif r.video_id:
            self.url.clear()
            if play:
                self.play_video(r.video_id, start=r.start or None)
            else:
                self.enqueue([r.video_id])
            if r.playlist_id:
                self._load_playlist(r.playlist_id, play=False)

    def play_video(self, vid: str, start: float | None = None, paused: bool = False) -> None:
        if not self.player:
            self.toast.show_message("Trình phát chưa sẵn sàng")
            return
        self._save_position()
        if vid in self.queue:
            self.qidx = self.queue.index(vid)
        else:
            self.queue.insert(self.qidx + 1, vid)
            self.qidx += 1
        row = self.db.video(vid)
        if start is None:
            start = row.last_pos if (row and self.s.resume_playback and row.last_pos > 10) else 0.0
        self._title = row.title if row and row.title != vid else ""
        self.title.setText(self._title or "Đang tải…")
        self.db.touch_history(vid)
        self._last_saved = start
        self._sb_muted = False
        self.skipper.reset([])
        self.player.load(vid, start, paused=paused)
        self._fetch_segments(vid)
        self.bookmark_panel.refresh(vid)
        self.playlist_panel.current_video = vid
        self._refresh_visible_tab()
        if start > 10:
            self.toast.show_message(f"Tiếp tục từ {fmt_time(start)}", "Phát từ đầu",
                                    lambda: self.player.seek(0, relative=False))

    def play_queue(self, ids: list[str], index: int) -> None:
        if not ids:
            return
        self.queue = list(ids)
        self.qidx = -1
        self.play_video(ids[max(0, min(index, len(ids) - 1))])

    def enqueue(self, ids: list[str], titles: dict[str, str] | None = None) -> None:
        pid = self.db.ensure_playlist(QUEUE_PLAYLIST)
        n = self.db.add_to_playlist(pid, [(v, (titles or {}).get(v, "")) for v in ids])
        self.queue.extend(v for v in ids if v not in self.queue)
        self.playlist_panel.refresh_items()
        self.toast.show_message(f"Đã thêm {n} video vào Hàng chờ" if n else "Video đã có trong Hàng chờ")

    def next(self) -> None:
        if self.qidx + 1 < len(self.queue):
            self.qidx += 1
            self.play_video(self.queue[self.qidx])
        else:
            self.toast.show_message("Hết danh sách phát")

    def prev(self) -> None:
        if self.player and self.player.position > 5:
            self.player.seek(0, relative=False)
        elif self.qidx > 0:
            self.qidx -= 1
            self.play_video(self.queue[self.qidx])

    def _load_playlist(self, list_id: str, play: bool) -> None:
        self.toast.show_message("Đang đọc playlist…", ms=10000)

        def done(items):
            if not items:
                self.toast.show_message("Playlist trống hoặc riêng tư")
                return
            for it in items:
                self.db.upsert_video(it.id, it.title, it.channel, it.duration)
            self.enqueue([i.id for i in items], {i.id: i.title for i in items})
            if play:
                self.play_queue([i.id for i in items], 0)
        run_async(extractor.playlist, list_id, on_done=done,
                  on_error=lambda m: self.toast.show_message("⚠ Không đọc được playlist: " + m, ms=7000))

    # ================= tìm kiếm =================
    def search(self, query: str) -> None:
        self.tabs.setCurrentWidget(self.search_panel)
        self.search_panel.status.setText(f"Đang tìm “{query}”…")
        if self._search_task:
            self._search_task.cancel()

        def done(items):
            for it in items:
                self.db.upsert_video(it.id, it.title, it.channel, it.duration)
            self.search_panel.status.setText(f"{len(items)} kết quả cho “{query}”")
            self.search_panel.list.set_videos(
                [(i.id, i.title, " · ".join(x for x in (i.channel, fmt_time(i.duration) if i.duration else "") if x))
                 for i in items])
        self._search_task = run_async(extractor.search, query, on_done=done,
                                      on_error=lambda m: self.search_panel.status.setText("⚠ " + m))

    # ================= sự kiện player =================
    def _on_time(self, t: float) -> None:
        self.controls.set_position(t)
        p = self.player
        if not p:
            return
        if self.s.sb_enabled:
            seg = self.skipper.check(t)
            if seg:
                p.seek(seg.end, relative=False, exact=True)
                self.toast.show_message(f"Đã bỏ qua: {seg.label} ({fmt_time(seg.end - seg.start)})",
                                        "Hoàn tác", partial(self._undo_skip, seg))
            mute = self.skipper.should_mute(t)
            if mute != self._sb_muted:
                self._sb_muted = mute
                p.set_muted(mute or self.controls.mute.isChecked())
        if abs(t - self._last_saved) >= 5:
            self._save_position()

    def _undo_skip(self, seg) -> None:
        self.skipper.undo(seg)
        if self.player:
            self.player.seek(seg.start, relative=False, exact=True)

    def _on_title(self, title: str) -> None:
        self._title = title
        self.title.setText(title)
        self.setWindowTitle(f"{title} – Xem Sạch")
        if self.player and self.player.video_id:
            self.db.upsert_video(self.player.video_id, title, duration=self.player.duration)
            self._refresh_visible_tab()

    def _on_ended(self) -> None:
        if self.player and self.player.video_id:
            self.db.save_position(self.player.video_id, 0)
        if self.qidx + 1 < len(self.queue):
            self.next()

    def _save_position(self) -> None:
        p = self.player
        if p and p.video_id and p.position > 0:
            self.db.save_position(p.video_id, p.position, p.duration)
            self._last_saved = p.position

    # ================= SponsorBlock =================
    def _fetch_segments(self, vid: str) -> None:
        if not self.s.sb_enabled or not self.s.sb_categories:
            return
        cached = self.db.sb_cache_get(vid)
        if cached is not None:
            self._apply_segments(vid, from_cache(cached))
            return

        def done(segs):
            self.db.sb_cache_put(vid, to_cache(segs))
            self._apply_segments(vid, segs)
        run_async(lambda _ctx: self.sb.fetch(vid, self.s.sb_categories), on_done=done,
                  on_error=lambda m: log.info("SponsorBlock: %s", m))

    def _apply_segments(self, vid: str, segs) -> None:
        if self.player and self.player.video_id == vid:
            self.skipper.enabled = set(self.s.sb_categories)
            self.skipper.reset(segs)
            if segs:
                log.info("SponsorBlock: %d đoạn cho %s", len(segs), vid)

    # ================= điều khiển =================
    def toggle_pause(self) -> None:
        if self.player:
            self.player.toggle_pause()

    def seek(self, delta: float) -> None:
        if self.player:
            self.player.seek(delta)

    def seek_percent(self, pct: int) -> None:
        if self.player and self.player.duration:
            self.player.seek(self.player.duration * pct / 100, relative=False)

    def set_speed(self, v: float) -> None:
        if self.player:
            v = self.player.set_speed(v)
            self.controls.speed.setText(f"{v:.2f}×")
            self.toast.show_message(f"Tốc độ {v:g}×", ms=1200)

    def step_speed(self, direction: int) -> None:
        self.set_speed(self.s.speed + direction * SPEED_STEP)

    def change_volume(self, delta: int) -> None:
        if self.player:
            v = self.player.set_volume(self.s.volume + delta)
            self.controls.volume.blockSignals(True)
            self.controls.volume.setValue(v)
            self.controls.volume.blockSignals(False)
            self.toast.show_message(f"Âm lượng {v}%", ms=1000)

    def toggle_mute(self) -> None:
        self.controls.mute.toggle()

    def set_audio_only(self, on: bool) -> None:
        if self.player:
            self.player.set_audio_only(on)
        self.toast.show_message("Chế độ chỉ nghe: BẬT – chỉ tải luồng âm thanh" if on else "Đã bật lại video",
                                ms=2000)

    def set_quality(self, q: int) -> None:
        self.controls.quality.setText(f"{q}p")
        if self.player:
            self.player.set_quality(q)

    def toggle_fullscreen(self) -> None:
        if self.pip.active:
            self._toggle_pip()
            return
        if self.isFullScreen():
            self.showNormal()
            self._set_chrome_hidden(False)
        else:
            self._set_chrome_hidden(True)
            self.showFullScreen()

    def _escape(self) -> None:
        if self.pip.active:
            self._toggle_pip()
        elif self.isFullScreen():
            self.toggle_fullscreen()

    def _toggle_pip(self) -> None:
        self.controls.pip.toggle()       # toggled → pip.enter/exit

    def _set_chrome_hidden(self, hidden: bool) -> None:
        self.topbar.setVisible(not hidden)
        self.tabs.setVisible(not hidden)
        self.title.setVisible(not hidden)

    def _set_pip_chrome(self, pip: bool) -> None:
        self._set_chrome_hidden(pip)
        self.controls.set_compact(pip)
        self.surface.pip_mode = pip

    def _surface_menu(self, pos) -> None:
        m = QMenu(self)
        if self.pip.active:
            op = m.addMenu("Độ trong suốt")
            for v in (1.0, 0.9, 0.75, 0.6, 0.45):
                a = op.addAction(f"{int(v * 100)}%", partial(self.pip.set_opacity, v))
                a.setCheckable(True)
                a.setChecked(abs(self.pip.opacity - v) < 0.01)
            sz = m.addMenu("Kích thước")
            for name in PRESET_SIZES:
                sz.addAction(name, partial(self.pip.set_size, name))
            cn = m.addMenu("Vị trí")
            for c in CORNERS:
                cn.addAction(c, partial(self.pip.snap, c))
            m.addAction("Thoát PiP", self._toggle_pip)
        else:
            m.addAction("Picture-in-Picture", self._toggle_pip)
            m.addAction("Toàn màn hình", self.toggle_fullscreen)
        m.addSeparator()
        m.addAction("Đánh dấu mốc tại đây", lambda: self.add_bookmark(""))
        m.addAction("Sao chép link tại thời điểm này", self._copy_link)
        m.exec(pos)

    def _copy_link(self) -> None:
        from PySide6.QtGui import QGuiApplication
        if self.player and self.player.video_id:
            QGuiApplication.clipboard().setText(watch_url(self.player.video_id, self.player.position))
            self.toast.show_message("Đã sao chép link", ms=1500)

    # ================= mốc thời gian =================
    def add_bookmark(self, note: str) -> None:
        p = self.player
        if not p or not p.video_id:
            return
        self.db.add_bookmark(p.video_id, p.position, note)
        self.bookmark_panel.refresh(p.video_id)
        self.toast.show_message(f"Đã lưu mốc {fmt_time(p.position)}", ms=1500)

    def _jump_bookmark(self, vid: str, t: float) -> None:
        if self.player and self.player.video_id == vid:
            self.player.seek(t, relative=False, exact=True)
        else:
            self.play_video(vid, start=t)

    # ================= tải xuống =================
    def start_download(self, vid: str | None, kind: str, height: int) -> None:
        vid = vid or (self.player.video_id if self.player else None)
        if not vid:
            self.toast.show_message("Chưa có video để tải")
            return
        row = self.db.video(vid)
        title = row.title if row else vid
        job = DownloadJob(vid, title, kind, height or 1080, self.s.download_dir,
                          find_tool("ffmpeg", self.s.ffmpeg_path))
        self._dl_seq += 1
        jid = self._dl_seq
        label = KINDS[kind] + (f" {height}p" if kind == "video" else "")
        self.download_panel.add_job(jid, title, label)

        def progress(d):
            st = d.get("status")
            if st == "downloading":
                spd = d.get("speed") or 0
                self.download_panel.update_job(jid, d["percent"], f"{d['percent']:.0f}% · {spd / 1e6:.1f} MB/s")
            elif st == "processing":
                self.download_panel.update_job(jid, 100, "Đang xử lý…")
            elif st == "warning":
                self.toast.show_message("⚠ " + d["message"], ms=6000)

        def done(path):
            self.download_panel.update_job(jid, 100, "Xong ✓", finished=True)
            self.toast.show_message(f"Tải xong: {title}", ms=3000)
            self._downloads.pop(jid, None)

        def failed(msg):
            self.download_panel.update_job(jid, 0, msg[:60], finished=True)
            self._downloads.pop(jid, None)
            if msg != "Đã huỷ":
                self.toast.show_message("⚠ Tải lỗi: " + msg, ms=7000)

        self._downloads[jid] = run_async(run_download, job, on_done=done, on_error=failed, on_progress=progress)
        self.tabs.setCurrentWidget(self.download_panel)

    def _cancel_download(self, jid: int) -> None:
        task = self._downloads.get(jid)
        if task:
            task.cancel()
            self.download_panel.update_job(jid, text="Đang huỷ…")

    # ================= menu chuột phải cho danh sách video =================
    def _video_menu(self, ids: list[str]) -> QMenu:
        m = QMenu(self)
        m.addAction("▶ Phát", lambda: self.play_queue(ids, 0))
        m.addAction("Thêm vào Hàng chờ", lambda: self.enqueue(ids))
        pl = m.addMenu("Thêm vào danh sách")
        for pid, name in self.db.playlists():
            pl.addAction(name, partial(self._add_to_playlist, pid, ids))
        if len(ids) == 1:
            dl = m.addMenu("Tải xuống")
            dl.addAction("Video MP4 1080p", partial(self.start_download, ids[0], "video", 1080))
            dl.addAction("Audio M4A", partial(self.start_download, ids[0], "m4a", 0))
            dl.addAction("Audio MP3", partial(self.start_download, ids[0], "mp3", 0))
            m.addAction("Sao chép link", lambda: self._copy_text(watch_url(ids[0])))
        return m

    def _add_to_playlist(self, pid: int, ids: list[str]) -> None:
        n = self.db.add_to_playlist(pid, [(v, "") for v in ids])
        self.playlist_panel.refresh()
        self.toast.show_message(f"Đã thêm {n} video", ms=1500)

    @staticmethod
    def _copy_text(text: str) -> None:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(text)

    def _tab_changed(self, _i: int) -> None:
        self._refresh_visible_tab()

    def _refresh_visible_tab(self) -> None:
        w = self.tabs.currentWidget()
        cur = self.player.video_id if self.player else None
        if w is self.history_panel:
            self.history_panel.refresh(cur)
        elif w is self.playlist_panel:
            self.playlist_panel.refresh_items()

    # ================= cài đặt & đóng =================
    def open_settings(self) -> None:
        dlg = SettingsDialog(self.s, self)
        if dlg.exec():
            old_q = self.s.quality
            dlg.apply()
            self.skipper.enabled = set(self.s.sb_categories)
            self.download_panel.set_dir(self.s.download_dir)
            if self.s.quality != old_q:
                self.set_quality(self.s.quality)
            self.db.save_settings(self.s.to_dict())

    def closeEvent(self, e: QCloseEvent) -> None:
        try:
            self._save_position()
            if self.pip.active:
                self.pip.remember_geometry()
            self.s.pip_geometry = self.pip.geometry
            self.s.pip_opacity = self.pip.opacity
            self.db.save_settings(self.s.to_dict())
            for t in list(self._downloads.values()):
                t.cancel()
            if self.hotkeys:
                self.hotkeys.unregister_all()
            if self.player:
                self.player.shutdown()
        except Exception:
            log.exception("Lỗi khi đóng")
        self.toast.close()
        super().closeEvent(e)
