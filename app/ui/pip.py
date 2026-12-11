"""Picture-in-Picture: thu gọn chính cửa sổ chính thành khung nổi luôn-trên-cùng.

Vì sao không mở cửa sổ mới: mpv vẽ thẳng vào HWND của widget video (`wid`),
không đổi được giữa chừng. Đổi cờ cửa sổ bằng Qt (setWindowFlags) sẽ tạo lại
HWND → mpv mất chỗ vẽ. Trên Windows ta sửa style + TOPMOST trực tiếp bằng
Win32 nên HWND được giữ nguyên, chuyển đổi tức thì và không giật video.
"""
from __future__ import annotations

import ctypes
import logging
import sys
from typing import Callable

from PySide6.QtCore import QByteArray, QRect
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

log = logging.getLogger(__name__)
IS_WINDOWS = sys.platform == "win32"

GWL_STYLE = -16
WS_CAPTION, WS_THICKFRAME = 0x00C00000, 0x00040000
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_FRAMECHANGED, SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x20, 0x10

PRESET_SIZES = {"Nhỏ": (384, 216), "Vừa": (512, 288), "Lớn": (720, 405)}
CORNERS = ("Dưới phải", "Dưới trái", "Trên phải", "Trên trái")


class _Win32:
    def __init__(self):
        from ctypes import wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wintypes.UINT]
        u.SetWindowPos.restype = wintypes.BOOL
        self.u = u

    def get_style(self, hwnd: int) -> int:
        return self.u.GetWindowLongPtrW(hwnd, GWL_STYLE)

    def set_style(self, hwnd: int, style: int) -> None:
        self.u.SetWindowLongPtrW(hwnd, GWL_STYLE, style)
        self.u.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED | SWP_NOACTIVATE)

    def topmost(self, hwnd: int, on: bool) -> None:
        if not self.u.SetWindowPos(hwnd, HWND_TOPMOST if on else HWND_NOTOPMOST, 0, 0, 0, 0,
                                   SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE):
            log.warning("SetWindowPos TOPMOST lỗi %d", ctypes.get_last_error())


class PipController:
    """enter()/exit() thu gọn/khôi phục; hide_chrome(bool) do MainWindow cung cấp."""

    def __init__(self, window: QWidget, hide_chrome: Callable[[bool], None],
                 opacity: float = 1.0, geometry: list[int] | None = None):
        self.w = window
        self.hide_chrome = hide_chrome
        self.opacity = opacity
        self.geometry = list(geometry or [])
        self.active = False
        self._saved_geo: QByteArray | None = None
        self._saved_style = 0
        self._was_max = False
        self._win = _Win32() if IS_WINDOWS else None

    def _hwnd(self) -> int:
        return int(self.w.winId())

    def toggle(self) -> None:
        self.exit() if self.active else self.enter()

    def enter(self) -> None:
        if self.active:
            return
        self._was_max = self.w.isMaximized() or self.w.isFullScreen()
        if self._was_max:
            self.w.showNormal()
        self._saved_geo = self.w.saveGeometry()
        self.hide_chrome(True)
        self.w.setMinimumSize(200, 120)
        try:
            if self._win:
                h = self._hwnd()
                self._saved_style = self._win.get_style(h)
                self._win.set_style(h, self._saved_style & ~WS_CAPTION & ~WS_THICKFRAME)
                self._win.topmost(h, True)
            else:  # fallback đa nền tảng (có thể tạo lại cửa sổ)
                from PySide6.QtCore import Qt
                self.w.setWindowFlag(Qt.FramelessWindowHint, True)
                self.w.setWindowFlag(Qt.WindowStaysOnTopHint, True)
                self.w.show()
        except OSError as e:
            log.error("Không bật được PiP: %s", e)
        self.active = True
        self.w.setWindowOpacity(self.opacity)
        self.w.setGeometry(self._initial_rect())

    def exit(self) -> None:
        if not self.active:
            return
        self.remember_geometry()
        try:
            if self._win:
                h = self._hwnd()
                self._win.topmost(h, False)
                self._win.set_style(h, self._saved_style)
            else:
                from PySide6.QtCore import Qt
                self.w.setWindowFlag(Qt.FramelessWindowHint, False)
                self.w.setWindowFlag(Qt.WindowStaysOnTopHint, False)
                self.w.show()
        except OSError as e:
            log.error("Không tắt được PiP: %s", e)
        self.active = False
        self.w.setWindowOpacity(1.0)
        self.hide_chrome(False)
        self.w.setMinimumSize(760, 480)
        if self._saved_geo:
            self.w.restoreGeometry(self._saved_geo)
        if self._was_max:
            self.w.showMaximized()

    # ---------- tuỳ chỉnh ----------
    def set_opacity(self, value: float) -> None:
        self.opacity = max(0.3, min(1.0, value))
        if self.active:
            self.w.setWindowOpacity(self.opacity)

    def set_size(self, name: str) -> None:
        w, h = PRESET_SIZES.get(name, PRESET_SIZES["Vừa"])
        g = self.w.geometry()
        self.w.setGeometry(QRect(g.right() - w, g.bottom() - h, w, h))
        self.remember_geometry()

    def snap(self, corner: str) -> None:
        g = self.w.geometry()
        self.w.setGeometry(self._corner_rect(corner, g.width(), g.height()))
        self.remember_geometry()

    def remember_geometry(self) -> None:
        if self.active:
            g = self.w.geometry()
            self.geometry = [g.x(), g.y(), g.width(), g.height()]

    def _initial_rect(self) -> QRect:
        if len(self.geometry) == 4:
            r = QRect(*self.geometry)
            screen = QGuiApplication.screenAt(r.center())
            if screen and screen.availableGeometry().intersects(r):
                return r
        return self._corner_rect("Dưới phải", *PRESET_SIZES["Vừa"])

    def _corner_rect(self, corner: str, w: int, h: int) -> QRect:
        screen = self.w.screen() or QGuiApplication.primaryScreen()
        a = screen.availableGeometry()
        m = 16
        x = a.right() - w - m if "phải" in corner else a.left() + m
        y = a.bottom() - h - m if "Dưới" in corner else a.top() + m
        return QRect(x, y, w, h)
