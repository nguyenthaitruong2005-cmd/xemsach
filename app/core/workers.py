"""Chạy việc nặng (mạng, yt-dlp) trên QThreadPool và trả kết quả về luồng UI an toàn.

    run_async(fn, arg1, on_done=..., on_error=..., on_progress=...)
    fn(ctx, arg1)  # ctx.progress(x), ctx.cancelled

Tín hiệu đi qua một QObject `_Relay` sống ở luồng chính với QueuedConnection,
nên callback luôn chạy trên luồng UI (an toàn để chạm vào widget/SQLite).
"""
from __future__ import annotations

import logging
import threading
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot

log = logging.getLogger(__name__)
_alive: set["Task"] = set()


class Cancelled(Exception):
    """Ném ra bên trong tác vụ khi người dùng huỷ."""


class _Relay(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(object)

    def __init__(self, on_done, on_error, on_progress):
        super().__init__()
        self._cb = (on_done, on_error, on_progress)
        self.done.connect(self._done, Qt.QueuedConnection)
        self.failed.connect(self._failed, Qt.QueuedConnection)
        self.progress.connect(self._progress, Qt.QueuedConnection)

    finished: Callable[[], None] = staticmethod(lambda: None)

    @Slot(object)
    def _done(self, v):
        try:
            if self._cb[0]:
                self._safe(self._cb[0], v)
        finally:
            self.finished()

    @Slot(str)
    def _failed(self, msg):
        try:
            if self._cb[1]:
                self._safe(self._cb[1], msg)
            else:
                log.warning("Tác vụ nền lỗi: %s", msg)
        finally:
            self.finished()

    @Slot(object)
    def _progress(self, v):
        if self._cb[2]:
            self._safe(self._cb[2], v)

    @staticmethod
    def _safe(fn, v):
        try:
            fn(v)
        except Exception:  # lỗi trong callback UI không được làm sập app
            log.exception("Lỗi trong callback")


class TaskContext:
    def __init__(self, relay: _Relay):
        self._relay = relay
        self._cancel = threading.Event()

    def progress(self, value: Any) -> None:
        self._relay.progress.emit(value)

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def check(self) -> None:
        if self._cancel.is_set():
            raise Cancelled()


class Task(QRunnable):
    def __init__(self, fn: Callable[..., Any], args, kwargs, on_done, on_error, on_progress):
        super().__init__()
        self.setAutoDelete(False)
        self.relay = _Relay(on_done, on_error, on_progress)
        self.ctx = TaskContext(self.relay)
        self._fn, self._args, self._kwargs = fn, args, kwargs

    def cancel(self) -> None:
        self.ctx._cancel.set()

    def run(self) -> None:
        try:
            result = self._fn(self.ctx, *self._args, **self._kwargs)
        except Cancelled:
            self.relay.failed.emit("Đã huỷ")
        except Exception as e:
            log.debug("Task lỗi:\n%s", traceback.format_exc())
            self.relay.failed.emit(str(e) or e.__class__.__name__)
        else:
            self.relay.done.emit(result)


def run_async(fn: Callable[..., Any], *args, on_done=None, on_error=None, on_progress=None,
              pool: QThreadPool | None = None, **kwargs) -> Task:
    task = Task(fn, args, kwargs, on_done, on_error, on_progress)
    _alive.add(task)                       # giữ tham chiếu tới khi kết quả về tới luồng UI
    task.relay.finished = lambda: _alive.discard(task)
    (pool or QThreadPool.globalInstance()).start(task)
    return task
