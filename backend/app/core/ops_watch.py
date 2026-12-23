"""Watches what no request can report: memory, disk space, worker
threads and the background threads. One daemon thread; each look reads a
few small files."""

import logging
import shutil
import threading
from pathlib import Path

from app.core import alerts
from app.core.config import settings

logger = logging.getLogger("app.ops")

WATCH_SECONDS = 2.0
WAITING_LOOKS = 5  # requests waiting for a worker this many looks in a row
MB = 1024 * 1024


def _number(path: str) -> int | None:
    try:
        return int(Path(path).read_text(encoding="ascii"))
    except (OSError, ValueError):  # missing, or "max"
        return None


def _field(path: str, name: str) -> int | None:
    try:
        for line in Path(path).read_text(encoding="ascii").splitlines():
            parts = line.replace(":", " ").split()
            if parts and parts[0] == name:
                return int(parts[1])
    except (OSError, ValueError):
        pass
    return None


def free_memory_mb(root: str = "/") -> int | None:
    """What can still be used before something is killed: the machine's
    own figure, or the container's limit if that is nearer."""
    base = root.rstrip("/")
    found = []
    machine = _field(f"{base}/proc/meminfo", "MemAvailable")
    if machine is not None:
        found.append(machine * 1024)
    # Linux control groups, version 2 and then 1. The file cache counts as
    # free: the kernel gives it back. Shared memory is part of it but is not.
    group = f"{base}/sys/fs/cgroup"
    for limit, usage, stat, cache, shared in (
        ("memory.max", "memory.current", "memory.stat", "file", "shmem"),
        (
            "memory/memory.limit_in_bytes",
            "memory/memory.usage_in_bytes",
            "memory/memory.stat",
            "total_cache",
            "total_shmem",
        ),
    ):
        most, used = _number(f"{group}/{limit}"), _number(f"{group}/{usage}")
        if most is not None and used is not None:
            cached = (_field(f"{group}/{stat}", cache) or 0) - (_field(f"{group}/{stat}", shared) or 0)
            found.append(most - used + cached)
    return min(found) // MB if found else None


class OpsWatch:
    def __init__(self, limiter=None, workers=(), monitor=None) -> None:
        self._limiter, self._workers = limiter, workers
        self._monitor = monitor or alerts.monitor
        self._waiting = 0
        self._looks = 0
        self._stop = threading.Event()

    def look(self) -> None:
        self._memory()
        self._threads()
        if self._looks % 30 == 0:  # once a minute
            self._storage()
        self._looks += 1

    def _memory(self) -> None:
        free = free_memory_mb()
        if free is None:
            return
        if free < settings.ALERT_MIN_FREE_MEMORY_MB:
            self._monitor.raise_alert("memory_low", detail=f"{max(free, 0)}MB-free")
        elif free >= 1.5 * settings.ALERT_MIN_FREE_MEMORY_MB:
            self._monitor.worked("memory_low")

    def _threads(self) -> None:
        if self._limiter is not None:
            self._waiting = self._waiting + 1 if self._limiter.statistics().tasks_waiting else 0
            if self._waiting >= WAITING_LOOKS:
                self._monitor.raise_alert("workers_exhausted")
            elif self._waiting == 0:
                self._monitor.worked("workers_exhausted")
        for worker in self._workers:
            if worker.thread is not None and not worker.thread.is_alive():
                self._monitor.raise_alert("background_work_failing", detail="stopped")

    def _storage(self) -> None:
        try:
            disk = shutil.disk_usage("storage")
        except OSError:
            return
        if disk.free < disk.total * settings.ALERT_MIN_FREE_STORAGE_PERCENT / 100:
            self._monitor.raise_alert("storage_low")
        else:
            self._monitor.worked("storage_low")

    def start(self) -> None:
        threading.Thread(target=self._run, name="ops-watch", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.look()
            except Exception as exc:  # noqa: BLE001 (watching must never stop)
                logger.warning("Resource check failed", extra={"error_type": type(exc).__name__})
            self._stop.wait(WATCH_SECONDS)
