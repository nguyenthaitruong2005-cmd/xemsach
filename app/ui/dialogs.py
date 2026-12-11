"""Hộp thoại Cài đặt."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from ..config import QUALITIES, Settings, find_tool
from ..core.sponsorblock import CATEGORY_LABELS


def _path_row(edit: QLineEdit, pick_dir: bool, title: str) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    btn = QPushButton("…")
    btn.setFixedWidth(36)

    def pick():
        if pick_dir:
            p = QFileDialog.getExistingDirectory(w, title, edit.text())
        else:
            p, _ = QFileDialog.getOpenFileName(w, title, edit.text(), "Chương trình (*.exe);;Tất cả (*)")
        if p:
            edit.setText(p)
    btn.clicked.connect(pick)
    lay.addWidget(edit, 1)
    lay.addWidget(btn)
    return w


class SettingsDialog(QDialog):
    def __init__(self, s: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cài đặt")
        self.setMinimumWidth(520)
        self.s = s

        self.quality = QComboBox()
        for q in QUALITIES:
            self.quality.addItem(f"{q}p", q)
        self.quality.setCurrentIndex(max(0, self.quality.findData(s.quality)))
        self.hwdec = QComboBox()
        self.hwdec.addItems(["auto-safe", "d3d11va", "dxva2", "nvdec", "no"])
        self.hwdec.setCurrentText(s.hwdec)
        self.resume = QCheckBox("Tiếp tục từ chỗ đã xem")
        self.resume.setChecked(s.resume_playback)
        self.hotkeys = QCheckBox("Phím tắt toàn cục (khởi động lại để áp dụng)")
        self.hotkeys.setChecked(s.global_hotkeys)

        play = QGroupBox("Phát")
        f = QFormLayout(play)
        f.addRow("Chất lượng mặc định", self.quality)
        f.addRow("Giải mã phần cứng", self.hwdec)
        f.addRow(self.resume)
        f.addRow(self.hotkeys)

        sb = QGroupBox("SponsorBlock – tự bỏ qua")
        sb.setCheckable(True)
        sb.setChecked(s.sb_enabled)
        self.sb_group = sb
        v = QVBoxLayout(sb)
        self.sb_checks: dict[str, QCheckBox] = {}
        for key, label in CATEGORY_LABELS.items():
            c = QCheckBox(label)
            c.setChecked(key in s.sb_categories)
            self.sb_checks[key] = c
            v.addWidget(c)

        tools = QGroupBox("Công cụ & tải xuống")
        t = QFormLayout(tools)
        self.dl_dir = QLineEdit(s.download_dir)
        self.ffmpeg = QLineEdit(s.ffmpeg_path)
        self.ffmpeg.setPlaceholderText(find_tool("ffmpeg") or "Chưa tìm thấy – cần cho MP3 và video >360p")
        self.ytdlp = QLineEdit(s.ytdlp_path)
        self.ytdlp.setPlaceholderText(find_tool("yt-dlp") or "Chưa tìm thấy yt-dlp")
        t.addRow("Thư mục tải", _path_row(self.dl_dir, True, "Chọn thư mục tải"))
        t.addRow("ffmpeg", _path_row(self.ffmpeg, False, "Chọn ffmpeg"))
        t.addRow("yt-dlp", _path_row(self.ytdlp, False, "Chọn yt-dlp"))

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        for w in (play, sb, tools, buttons):
            lay.addWidget(w)

    def apply(self) -> Settings:
        s = self.s
        s.quality = int(self.quality.currentData())
        s.hwdec = self.hwdec.currentText()
        s.resume_playback = self.resume.isChecked()
        s.global_hotkeys = self.hotkeys.isChecked()
        s.sb_enabled = self.sb_group.isChecked()
        s.sb_categories = [k for k, c in self.sb_checks.items() if c.isChecked()]
        s.download_dir = self.dl_dir.text().strip() or s.download_dir
        s.ffmpeg_path = self.ffmpeg.text().strip()
        s.ytdlp_path = self.ytdlp.text().strip()
        return s
