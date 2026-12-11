"""Các tab bên phải: Tìm kiếm, Danh sách phát, Lịch sử, Mốc thời gian, Tải xuống."""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QProgressBar,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core.storage import QUEUE_PLAYLIST, Storage, StorageError
from ..core.urls import fmt_time

ROLE_ID = Qt.UserRole
ROLE_EXTRA = Qt.UserRole + 1


def _small_btn(text: str, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setToolTip(tip)
    b.setFocusPolicy(Qt.NoFocus)
    return b


class VideoList(QListWidget):
    """Danh sách video. Nhấp đúp = phát; chuột phải = menu do bên ngoài cung cấp."""
    activatedVideo = Signal(str, int)         # video_id, row

    def __init__(self, menu_factory: Callable[[list[str]], QMenu] | None = None, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setUniformItemSizes(True)
        self.setWordWrap(True)
        self.itemActivated.connect(lambda it: self.activatedVideo.emit(it.data(ROLE_ID), self.row(it)))
        self._menu_factory = menu_factory
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

    def set_videos(self, rows: list[tuple[str, str, str]], current: str | None = None) -> None:
        """rows: [(id, title, subtitle)]"""
        self.clear()
        for vid, title, sub in rows:
            it = QListWidgetItem(f"{title}\n{sub}" if sub else title)
            it.setData(ROLE_ID, vid)
            it.setToolTip(title)
            if vid == current:
                f = it.font()
                f.setBold(True)
                it.setFont(f)
            self.addItem(it)

    def ids(self) -> list[str]:
        return [self.item(i).data(ROLE_ID) for i in range(self.count())]

    def selected_ids(self) -> list[str]:
        return [it.data(ROLE_ID) for it in self.selectedItems()]

    def _menu(self, pos: QPoint) -> None:
        ids = self.selected_ids()
        if ids and self._menu_factory:
            self._menu_factory(ids).exec(self.viewport().mapToGlobal(pos))


class SearchPanel(QWidget):
    def __init__(self, menu_factory, parent=None):
        super().__init__(parent)
        self.status = QLabel("Gõ từ khoá vào ô trên cùng rồi nhấn Enter.")
        self.status.setWordWrap(True)
        self.status.setObjectName("Muted")
        self.list = VideoList(menu_factory)
        lay = QVBoxLayout(self)
        lay.addWidget(self.status)
        lay.addWidget(self.list, 1)


class PlaylistPanel(QWidget):
    playRequested = Signal(list, int)          # ids, start index

    def __init__(self, storage: Storage, menu_factory, parent=None):
        super().__init__(parent)
        self.db = storage
        self.combo = QComboBox()
        self.combo.currentIndexChanged.connect(lambda *_: self.refresh_items())
        new = _small_btn("＋", "Danh sách mới")
        new.clicked.connect(self._new)
        delete = _small_btn("🗑", "Xoá danh sách")
        delete.clicked.connect(self._delete)
        top = QHBoxLayout()
        top.addWidget(self.combo, 1)
        top.addWidget(new)
        top.addWidget(delete)

        self.list = VideoList(menu_factory)
        self.list.activatedVideo.connect(lambda _vid, row: self.playRequested.emit(self.list.ids(), row))
        play = _small_btn("▶ Phát tất cả")
        play.clicked.connect(lambda: self.list.count() and self.playRequested.emit(self.list.ids(), 0))
        up = _small_btn("▲", "Lên")
        up.clicked.connect(lambda: self._move(-1))
        down = _small_btn("▼", "Xuống")
        down.clicked.connect(lambda: self._move(1))
        rm = _small_btn("✕ Xoá mục")
        rm.clicked.connect(self._remove)
        bottom = QHBoxLayout()
        for w in (play, up, down, rm):
            bottom.addWidget(w)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.list, 1)
        lay.addLayout(bottom)
        self.current_video: str | None = None
        self.refresh()

    def playlist_id(self) -> int | None:
        return self.combo.currentData()

    def refresh(self, select: int | None = None) -> None:
        keep = select if select is not None else self.playlist_id()
        self.combo.blockSignals(True)
        self.combo.clear()
        for pid, name in self.db.playlists():
            self.combo.addItem(name, pid)
        idx = self.combo.findData(keep) if keep is not None else 0
        self.combo.setCurrentIndex(max(0, idx))
        self.combo.blockSignals(False)
        self.refresh_items()

    def refresh_items(self) -> None:
        pid = self.playlist_id()
        if pid is None:
            return
        rows = self.db.playlist_items(pid)
        self.list.set_videos([(r.id, r.title, (fmt_time(r.duration) if r.duration else "") +
                               (f" · đang xem {fmt_time(r.last_pos)}" if r.last_pos else "")) for r in rows],
                             self.current_video)

    def _new(self) -> None:
        name, ok = QInputDialog.getText(self, "Danh sách mới", "Tên danh sách:")
        if ok and name.strip():
            try:
                self.refresh(self.db.ensure_playlist(name))
            except StorageError as e:
                QMessageBox.warning(self, "Lỗi", str(e))

    def _delete(self) -> None:
        pid = self.playlist_id()
        if pid is None or self.combo.currentText() == QUEUE_PLAYLIST:
            return
        if QMessageBox.question(self, "Xoá danh sách", f"Xoá “{self.combo.currentText()}”?") == QMessageBox.Yes:
            self.db.delete_playlist(pid)
            self.refresh()

    def _move(self, delta: int) -> None:
        ids = self.list.selected_ids()
        pid = self.playlist_id()
        if len(ids) == 1 and pid is not None:
            self.db.move_item(pid, ids[0], delta)
            row = self.list.currentRow()
            self.refresh_items()
            self.list.setCurrentRow(max(0, min(self.list.count() - 1, row + delta)))

    def _remove(self) -> None:
        pid = self.playlist_id()
        for vid in self.list.selected_ids():
            self.db.remove_from_playlist(pid, vid)
        self.refresh_items()


class HistoryPanel(QWidget):
    def __init__(self, storage: Storage, menu_factory, parent=None):
        super().__init__(parent)
        self.db = storage
        self.list = VideoList(menu_factory)
        clear = _small_btn("Xoá lịch sử")
        clear.clicked.connect(self._clear)
        lay = QVBoxLayout(self)
        lay.addWidget(self.list, 1)
        lay.addWidget(clear, 0, Qt.AlignRight)

    def refresh(self, current: str | None = None) -> None:
        rows = self.db.history()
        self.list.set_videos([(r.id, r.title, datetime.fromtimestamp(r.watched_at).strftime("%d/%m %H:%M") +
                               (f" · dừng ở {fmt_time(r.last_pos)}" if r.last_pos else "")) for r in rows], current)

    def _clear(self) -> None:
        if QMessageBox.question(self, "Xoá lịch sử", "Xoá toàn bộ lịch sử xem?") == QMessageBox.Yes:
            self.db.clear_history()
            self.refresh()


class BookmarkPanel(QWidget):
    jumpRequested = Signal(str, float)
    addRequested = Signal(str)                # ghi chú

    def __init__(self, storage: Storage, parent=None):
        super().__init__(parent)
        self.db = storage
        self.video_id: str | None = None
        self.scope = QComboBox()
        self.scope.addItems(["Video đang xem", "Tất cả video"])
        self.scope.currentIndexChanged.connect(lambda *_: self.refresh())
        self.note = QLineEdit()
        self.note.setPlaceholderText("Ghi chú tại thời điểm hiện tại… (Enter)")
        self.note.returnPressed.connect(self._add)
        add = _small_btn("Lưu")
        add.clicked.connect(self._add)
        row = QHBoxLayout()
        row.addWidget(self.note, 1)
        row.addWidget(add)
        self.list = QListWidget()
        self.list.itemActivated.connect(self._jump)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        copy = _small_btn("Sao chép dạng mục lục")
        copy.clicked.connect(self._copy)
        lay = QVBoxLayout(self)
        lay.addWidget(self.scope)
        lay.addLayout(row)
        lay.addWidget(self.list, 1)
        lay.addWidget(copy, 0, Qt.AlignRight)

    def refresh(self, video_id: str | None = None) -> None:
        if video_id is not None:
            self.video_id = video_id
        everything = self.scope.currentIndex() == 1
        items = self.db.bookmarks(None if everything else self.video_id) if (everything or self.video_id) else []
        self.list.clear()
        for b in items:
            text = f"{fmt_time(b.t)}  {b.note or '(không ghi chú)'}"
            if everything:
                text += f"\n{b.title}"
            it = QListWidgetItem(text)
            it.setData(ROLE_ID, b.video_id)
            it.setData(ROLE_EXTRA, (b.id, b.t))
            self.list.addItem(it)

    def _add(self) -> None:
        if self.video_id:
            self.addRequested.emit(self.note.text())
            self.note.clear()

    def _jump(self, it: QListWidgetItem) -> None:
        self.jumpRequested.emit(it.data(ROLE_ID), it.data(ROLE_EXTRA)[1])

    def _menu(self, pos: QPoint) -> None:
        it = self.list.itemAt(pos)
        if not it:
            return
        m = QMenu(self)
        m.addAction("Xoá mốc", lambda: (self.db.delete_bookmark(it.data(ROLE_EXTRA)[0]), self.refresh()))
        m.exec(self.list.viewport().mapToGlobal(pos))

    def _copy(self) -> None:
        from PySide6.QtGui import QGuiApplication
        lines = [self.list.item(i).text().split("\n")[0] for i in range(self.list.count())]
        if lines:
            QGuiApplication.clipboard().setText("\n".join(lines))


class DownloadPanel(QWidget):
    cancelRequested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Video", "Tiến độ", ""])
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.dir_label = QLabel()
        self.dir_label.setObjectName("Muted")
        open_dir = _small_btn("Mở thư mục tải")
        open_dir.clicked.connect(self._open_dir)
        row = QHBoxLayout()
        row.addWidget(self.dir_label, 1)
        row.addWidget(open_dir)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table, 1)
        lay.addLayout(row)
        self._rows: dict[int, int] = {}
        self.download_dir = ""

    def set_dir(self, path: str) -> None:
        self.download_dir = path
        self.dir_label.setText(path)

    def add_job(self, job_id: int, title: str, kind: str) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(f"{title}  [{kind}]"))
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setFormat("Đang chờ…")
        self.table.setCellWidget(r, 1, bar)
        cancel = _small_btn("Huỷ")
        cancel.clicked.connect(lambda: self.cancelRequested.emit(job_id))
        self.table.setCellWidget(r, 2, cancel)
        self._rows[job_id] = r

    def update_job(self, job_id: int, percent: float | None = None, text: str | None = None,
                   finished: bool = False) -> None:
        r = self._rows.get(job_id)
        if r is None:
            return
        bar: QProgressBar = self.table.cellWidget(r, 1)
        if percent is not None:
            bar.setValue(int(percent))
        if text:
            bar.setFormat(text)
        if finished:
            btn = self.table.cellWidget(r, 2)
            btn.setEnabled(False)

    def _open_dir(self) -> None:
        p = Path(self.download_dir)
        p.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(p))  # noqa: S606
        else:
            subprocess.Popen(["xdg-open" if sys.platform != "darwin" else "open", str(p)])
