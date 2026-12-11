"""Widget dùng chung: vùng video, thanh điều khiển, toast có nút Hoàn tác."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QSizeGrip, QSlider,
                               QToolButton, QWidget)

from ..core.urls import fmt_time


class VideoSurface(QWidget):
    """Widget có HWND riêng để mpv vẽ vào. Nhận chuột nhờ input-cursor-passthrough."""
    doubleClicked = Signal()
    clicked = Signal()
    wheel = Signal(int)
    contextMenu = Signal(QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_DontCreateNativeAncestors)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setStyleSheet("background:#000")
        self.setMinimumSize(160, 90)
        self.pip_mode = False
        self._press: QPoint | None = None

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.LeftButton:
            if self.pip_mode and self.window().windowHandle():
                # Kéo để di chuyển khung PiP (dùng cơ chế kéo của hệ điều hành).
                self.window().windowHandle().startSystemMove()
                return
            self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.LeftButton and self._press is not None:
            if (e.position().toPoint() - self._press).manhattanLength() < 6:
                self.clicked.emit()
            self._press = None
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.LeftButton:
            self.doubleClicked.emit()

    def wheelEvent(self, e: QWheelEvent) -> None:
        self.wheel.emit(1 if e.angleDelta().y() > 0 else -1)

    def contextMenuEvent(self, e) -> None:
        self.contextMenu.emit(e.globalPos())


def _btn(text: str, tip: str, checkable: bool = False) -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.NoFocus)        # để phím tắt luôn về cửa sổ chính
    return b


class ControlBar(QFrame):
    seekRequested = Signal(float)          # giây, tuyệt đối

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ControlBar")
        self._duration = 0.0
        self._dragging = False

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.slider.sliderPressed.connect(lambda: setattr(self, "_dragging", True))
        self.slider.sliderReleased.connect(self._release)
        self.slider.sliderMoved.connect(lambda v: self.time.setText(self._label(v / 1000 * self._duration)))
        self.time = QLabel("0:00 / 0:00")
        self.time.setObjectName("Time")

        self.prev = _btn("⏮", "Video trước")
        self.back = _btn("−10", "Lùi 10 giây (J)")
        self.play = _btn("▶", "Phát / Tạm dừng (Space)")
        self.fwd = _btn("+10", "Tới 10 giây (L)")
        self.next = _btn("⏭", "Video tiếp")
        self.speed = _btn("1.00×", "Tốc độ (Shift+< / Shift+>)")
        self.speed.setPopupMode(QToolButton.InstantPopup)
        self.mute = _btn("🔊", "Tắt tiếng (M)", checkable=True)
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 130)
        self.volume.setFixedWidth(90)
        self.volume.setFocusPolicy(Qt.NoFocus)
        self.audio = _btn("♪ Chỉ nghe", "Chế độ chỉ nghe – tiết kiệm băng thông (A)", checkable=True)
        self.quality = _btn("1080p", "Chất lượng video")
        self.quality.setPopupMode(QToolButton.InstantPopup)
        self.bookmark = _btn("🔖", "Đánh dấu mốc thời gian (B)")
        self.download = _btn("⭳", "Tải video / audio")
        self.download.setPopupMode(QToolButton.InstantPopup)
        self.pip = _btn("⧉ PiP", "Picture-in-Picture luôn nổi (P)", checkable=True)
        self.fullscreen = _btn("⛶", "Toàn màn hình (F)")
        self.grip = QSizeGrip(self)
        self.grip.hide()

        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.addWidget(self.slider, 1)
        row1.addWidget(self.time)
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(4)
        self._full_only = [self.prev, self.next, self.volume, self.audio, self.quality,
                           self.bookmark, self.download, self.fullscreen]
        for w in (self.prev, self.back, self.play, self.fwd, self.next, self.speed, self.mute, self.volume):
            row2.addWidget(w)
        row2.addStretch(1)
        for w in (self.audio, self.quality, self.bookmark, self.download, self.pip, self.fullscreen, self.grip):
            row2.addWidget(w)

        from PySide6.QtWidgets import QVBoxLayout
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 8)
        lay.setSpacing(2)
        lay.addLayout(row1)
        lay.addLayout(row2)

    def _label(self, pos: float) -> str:
        return f"{fmt_time(pos)} / {fmt_time(self._duration)}"

    def _release(self) -> None:
        self._dragging = False
        if self._duration:
            self.seekRequested.emit(self.slider.value() / 1000 * self._duration)

    def set_duration(self, d: float) -> None:
        self._duration = max(0.0, d)

    def set_position(self, pos: float) -> None:
        if self._dragging:
            return
        self.time.setText(self._label(pos))
        if self._duration:
            self.slider.blockSignals(True)
            self.slider.setValue(int(pos / self._duration * 1000))
            self.slider.blockSignals(False)

    def set_paused(self, paused: bool) -> None:
        self.play.setText("▶" if paused else "⏸")

    def set_compact(self, compact: bool) -> None:
        for w in self._full_only:
            w.setVisible(not compact)
        self.grip.setVisible(compact)


class Toast(QFrame):
    """Thông báo nổi ngắn (cửa sổ riêng để không bị video mpv che) + nút hành động."""

    def __init__(self, anchor: QWidget):
        super().__init__(anchor.window(), Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setObjectName("Toast")
        self.anchor = anchor
        self.text = QLabel()
        self.button = QPushButton("Hoàn tác")
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.clicked.connect(self._clicked)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 8, 8)
        lay.addWidget(self.text)
        lay.addWidget(self.button)
        self._timer = QTimer(self, singleShot=True, timeout=self.hide)
        self._callback = None

    def _clicked(self) -> None:
        self.hide()
        cb, self._callback = self._callback, None
        if cb:
            cb()

    def show_message(self, text: str, action_text: str | None = None, callback=None, ms: int = 4500) -> None:
        self._callback = callback
        self.text.setText(text)
        self.button.setVisible(bool(action_text and callback))
        if action_text:
            self.button.setText(action_text)
        self.adjustSize()
        a = self.anchor
        if a.isVisible():
            p = a.mapToGlobal(QPoint(16, a.height() - self.height() - 16))
            self.move(p)
        self.show()
        self.raise_()
        self._timer.start(ms)
