"""Phím tắt toàn cục (hoạt động cả khi app không được focus).

Windows: dùng RegisterHotKey của Win32 qua ctypes – không cần thư viện ngoài,
không hook bàn phím (an toàn, không bị antivirus nghi ngờ).
MainWindow.nativeEvent chuyển WM_HOTKEY vào `handle_native`.
Hệ điều hành khác: lớp vẫn tồn tại nhưng `supported` = False.
"""
from __future__ import annotations

import ctypes
import logging
import sys
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312
VK = {
    "MEDIA_PLAY_PAUSE": 0xB3, "MEDIA_NEXT": 0xB0, "MEDIA_PREV": 0xB1,
    "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
    "OEM_COMMA": 0xBC, "OEM_PERIOD": 0xBE,
}


@dataclass(frozen=True)
class Hotkey:
    action: str
    mods: int
    vk: int
    label: str


CA = MOD_CONTROL | MOD_ALT
DEFAULT_GLOBAL: list[Hotkey] = [
    Hotkey("play_pause", 0, VK["MEDIA_PLAY_PAUSE"], "Phím Play/Pause đa phương tiện"),
    Hotkey("next", 0, VK["MEDIA_NEXT"], "Phím Next"),
    Hotkey("prev", 0, VK["MEDIA_PREV"], "Phím Previous"),
    Hotkey("play_pause", CA, ord("K"), "Ctrl+Alt+K"),
    Hotkey("seek_back_10", CA, VK["LEFT"], "Ctrl+Alt+←"),
    Hotkey("seek_fwd_10", CA, VK["RIGHT"], "Ctrl+Alt+→"),
    Hotkey("speed_down", CA, VK["OEM_COMMA"], "Ctrl+Alt+,"),
    Hotkey("speed_up", CA, VK["OEM_PERIOD"], "Ctrl+Alt+."),
    Hotkey("toggle_pip", CA, ord("P"), "Ctrl+Alt+P"),
    Hotkey("mute", CA, ord("M"), "Ctrl+Alt+M"),
]


class GlobalHotkeys(QObject):
    triggered = Signal(str)

    def __init__(self, hwnd: int, parent: QObject | None = None):
        super().__init__(parent)
        self.hwnd = int(hwnd)
        self._ids: dict[int, str] = {}
        self._next_id = 0xA000
        self.failed: list[str] = []
        if IS_WINDOWS:
            from ctypes import wintypes
            self._user32 = ctypes.WinDLL("user32", use_last_error=True)
            self._user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
            self._user32.RegisterHotKey.restype = wintypes.BOOL
            self._user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
            self._user32.UnregisterHotKey.restype = wintypes.BOOL
            self._MSG = wintypes.MSG

    @property
    def supported(self) -> bool:
        return IS_WINDOWS

    def register_all(self, hotkeys: list[Hotkey] = DEFAULT_GLOBAL) -> list[str]:
        """Đăng ký; trả về danh sách phím bị chiếm bởi app khác."""
        self.failed = []
        for hk in hotkeys:
            if not self.register(hk):
                self.failed.append(hk.label)
        return self.failed

    def register(self, hk: Hotkey) -> bool:
        if not IS_WINDOWS:
            return False
        hid = self._next_id
        if not self._user32.RegisterHotKey(self.hwnd, hid, hk.mods | MOD_NOREPEAT, hk.vk):
            err = ctypes.get_last_error()
            log.warning("Không đăng ký được %s (WinError %d – có thể app khác đang dùng)", hk.label, err)
            return False
        self._ids[hid] = hk.action
        self._next_id += 1
        return True

    def unregister_all(self) -> None:
        if not IS_WINDOWS:
            return
        for hid in list(self._ids):
            self._user32.UnregisterHotKey(self.hwnd, hid)
        self._ids.clear()

    def handle_native(self, event_type: bytes, message: int) -> bool:
        """Gọi từ QWidget.nativeEvent. Trả về True nếu đã xử lý."""
        if not IS_WINDOWS or not self._ids or event_type != b"windows_generic_MSG":
            return False
        try:
            msg = self._MSG.from_address(int(message))
        except (TypeError, ValueError):
            return False
        if msg.message != WM_HOTKEY:
            return False
        action = self._ids.get(int(msg.wParam))
        if action:
            self.triggered.emit(action)
            return True
        return False
