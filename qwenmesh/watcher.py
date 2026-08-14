"""Design Decision #11: Event-driven bus notification (file watchers).

Replaces aggressive polling loops with filesystem event monitoring.
When the SQLite database file (or its WAL file) changes — i.e., another
agent inserts a task or result — workers wake up immediately instead of
waiting for the next poll cycle.

Architecture:
- Primary path: ``watchdog.Observer`` on the data directory. On Windows
  this uses ReadDirectoryChangesW, on Linux inotify, on macOS FSEvents.
  Near-zero latency, no polling at all.
- Fallback: a background daemon thread that stats the DB file + WAL file
  every ~250ms. Still far better than the default 2s poll interval and
  works without any extra dependencies.

Usage::

    from qwenmesh.watcher import BusEventWaiter

    waiter = BusEventWaiter(bus.db_path)
    await waiter.start()
    try:
        while True:
            if await run_once() == 0:
                # wait until a DB change fires, OR poll_interval elapses
                await waiter.wait(timeout=2.0)
    finally:
        await waiter.stop()
"""
from __future__ import annotations

import asyncio
import os
import threading
from pathlib import Path

from .logger import get_logger

log = get_logger("watcher")

try:
    from watchdog.observers import Observer
    from watchdog.events import FileSystemEventHandler
    HAVE_WATCHDOG = True
except ImportError:  # pragma: no cover - optional dependency
    Observer = None  # type: ignore
    FileSystemEventHandler = object  # type: ignore
    HAVE_WATCHDOG = False


class BusEventWaiter:
    """Wait for changes to the mesh bus SQLite database.

    Parameters
    ----------
    db_path : str | Path
        Path to the mesh bus database file (typically ``data/mesh_bus.db``).
    poll_interval_ms : int
        Fallback polling interval in milliseconds when ``watchdog`` is
        not available. Default 250ms — a good tradeoff between latency
        and system load.
    """

    def __init__(self, db_path: str | Path,
                 poll_interval_ms: int = 250) -> None:
        self.db_path = Path(db_path)
        self.dir_path = self.db_path.parent
        self.db_stem = self.db_path.name  # "mesh_bus.db"
        self._poll_ms = max(50, int(poll_interval_ms))

        self._loop: asyncio.AbstractEventLoop | None = None
        self._event: asyncio.Event | None = None

        # watchdog path
        self._observer: object | None = None
        # fallback path
        self._poll_thread: threading.Thread | None = None
        self._stop_flag = threading.Event()
        self._last_stat: tuple | None = None

    # ---------------------------------------------------------- internals
    def _file_stat(self) -> tuple:
        """(mtime_ns, size) for the DB and its WAL file."""
        try:
            st = self.db_path.stat()
            main = (st.st_mtime_ns, st.st_size)
        except OSError:
            main = (0, 0)
        try:
            wal = self.db_path.with_name(self.db_stem + "-wal").stat()
            wal_info = (wal.st_mtime_ns, wal.st_size)
        except OSError:
            wal_info = (0, 0)
        return (main, wal_info)

    def _notify(self) -> None:
        """Thread-safe wake-up of the asyncio loop."""
        if (self._loop is not None and self._event is not None
                and not self._loop.is_closed()):
            self._loop.call_soon_threadsafe(self._event.set)

    def _is_our_file(self, event_path: str) -> bool:
        try:
            name = os.path.basename(event_path)
        except Exception:
            return False
        return name == self.db_stem or name.startswith(self.db_stem + "-")

    # --------------------------------------------------------- lifecycle
    async def start(self) -> None:
        """Start the background watcher. Call once per event loop."""
        self._loop = asyncio.get_running_loop()
        self._event = asyncio.Event()
        self._stop_flag.clear()

        if HAVE_WATCHDOG:
            try:
                waiter_ref = self

                class _Handler(FileSystemEventHandler):  # type: ignore[misc]
                    def on_any_event(self, event):  # noqa: D401
                        if waiter_ref._is_our_file(
                                getattr(event, "src_path", "")):
                            waiter_ref._notify()

                observer = Observer()
                observer.schedule(_Handler(), str(self.dir_path),
                                  recursive=False)
                observer.daemon = True
                observer.start()
                self._observer = observer
                log.info("BusEventWaiter started (watchdog) on %s",
                         self.dir_path)
                return
            except Exception as exc:
                log.warning("watchdog Observer failed, using fallback: %s",
                            exc)

        # Fallback: cheap polling thread that checks mtime/size.
        self._last_stat = self._file_stat()

        def _poll_loop() -> None:
            interval_s = self._poll_ms / 1000.0
            while not self._stop_flag.is_set():
                self._stop_flag.wait(interval_s)
                if self._stop_flag.is_set():
                    break
                try:
                    new_stat = self._file_stat()
                    if new_stat != self._last_stat:
                        self._last_stat = new_stat
                        self._notify()
                except Exception:
                    pass

        self._poll_thread = threading.Thread(
            target=_poll_loop, daemon=True, name="bus-watcher-poll")
        self._poll_thread.start()
        log.info("BusEventWaiter started (fallback poll %dms) on %s",
                 self._poll_ms, self.db_path)

    async def stop(self) -> None:
        """Shut down the watcher. Safe to call multiple times."""
        self._stop_flag.set()

        if self._observer is not None:
            try:
                self._observer.stop()  # type: ignore[attr-defined]
                self._observer.join(timeout=2.0)  # type: ignore[attr-defined]
            except Exception:
                pass
            self._observer = None

        if self._poll_thread is not None:
            self._poll_thread.join(timeout=2.0)
            self._poll_thread = None

        log.debug("BusEventWaiter stopped")

    # ----------------------------------------------------------- waiting
    async def wait(self, timeout: float) -> bool:
        """Block until a DB change fires, or ``timeout`` seconds elapse.

        Returns ``True`` if a DB change was detected, ``False`` on timeout.
        Automatically clears the internal event flag on entry, so repeated
        calls correctly wait for the *next* change.
        """
        if self._event is None:
            await asyncio.sleep(timeout)
            return False
        self._event.clear()
        try:
            await asyncio.wait_for(self._event.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False

    # ------------------------------------------------------------ intros
    @property
    def using_watchdog(self) -> bool:
        """True if the primary watchdog path is active."""
        return self._observer is not None
