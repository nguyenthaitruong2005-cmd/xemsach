"""Điểm khởi động: log, bắt lỗi toàn cục, nạp cài đặt, mở cửa sổ chính."""
from __future__ import annotations

import logging
import sys
import traceback
from logging.handlers import RotatingFileHandler

from .config import APP_NAME, APP_VERSION, Settings, app_dir, data_dir, prepare_native_libs


def _setup_logging() -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = RotatingFileHandler(data_dir() / "xemsach.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    if sys.stderr:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)


def main() -> int:
    _setup_logging()
    log = logging.getLogger(APP_NAME)
    log.info("Khởi động %s %s", APP_NAME, APP_VERSION)
    prepare_native_libs()                     # phải trước khi import mpv

    from PySide6.QtWidgets import QApplication, QMessageBox

    from .core.storage import Storage, StorageError
    from .ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    qss = app_dir() / "app" / "ui" / "theme.qss"
    if not qss.is_file():
        qss = app_dir() / "theme.qss"
    try:
        app.setStyleSheet(qss.read_text(encoding="utf-8"))
    except OSError:
        log.warning("Không đọc được theme.qss – dùng giao diện mặc định")

    def excepthook(etype, value, tb):
        log.critical("Lỗi chưa xử lý:\n%s", "".join(traceback.format_exception(etype, value, tb)))
        QMessageBox.critical(None, "Lỗi", f"{etype.__name__}: {value}\n\nChi tiết trong {data_dir() / 'xemsach.log'}")
    sys.excepthook = excepthook

    try:
        storage = Storage(data_dir() / "xemsach.db")
    except StorageError as e:
        QMessageBox.critical(None, "Lỗi dữ liệu", str(e))
        return 1
    settings = Settings.from_dict(storage.load_settings())

    win = MainWindow(storage, settings)
    win.show()
    code = app.exec()
    storage.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
