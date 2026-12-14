"""Lightweight timing/memory bookkeeping for the Diagnostics page and benchmarks."""
from __future__ import annotations

import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field, asdict


@dataclass
class RunTimings:
    capture_ms: float = 0.0
    ocr_init_ms: float = 0.0
    ocr_ms: float = 0.0
    group_ms: float = 0.0
    translate_ms: float = 0.0
    layout_ms: float = 0.0
    overlay_ms: float = 0.0
    total_ms: float = 0.0
    blocks: int = 0
    translated_blocks: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    provider: str = ""
    model: str = ""
    retries: int = 0
    fallback_used: bool = False
    outcome: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Metrics:
    started_at: float = field(default_factory=time.time)
    last: RunTimings | None = None
    history: deque = field(default_factory=lambda: deque(maxlen=20))
    runs: int = 0
    startup_ms: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, timings: RunTimings) -> None:
        with self._lock:
            self.last = timings
            self.history.append(timings)
            self.runs += 1


class Stopwatch:
    def __init__(self) -> None:
        self._t = time.perf_counter()

    def lap_ms(self) -> float:
        now = time.perf_counter()
        ms = (now - self._t) * 1000.0
        self._t = now
        return ms


def process_rss_mb() -> float | None:
    """Resident memory of this process in MB (None if unavailable)."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
                return pmc.WorkingSetSize / (1024 * 1024)
            return None
        with open("/proc/self/statm") as fh:
            pages = int(fh.read().split()[1])
        import os
        return pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
    except Exception:
        return None


METRICS = Metrics()
