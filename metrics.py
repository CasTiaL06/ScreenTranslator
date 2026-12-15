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
    # --- block accounting (v0.2.1): detected -> skipped -> sent -> translated -> displayed ---
    lines_detected: int = 0
    skipped_target: int = 0           # already in the target language (local filter)
    skipped_non_linguistic: int = 0   # numbers / paths / known acronyms ...
    sent: int = 0                     # blocks that needed a provider
    unchanged_kept: int = 0           # provider confirmed "leave as is"
    missing: int = 0                  # asked for but never answered
    suspect: int = 0                  # answered, but looks untranslated / partial / too short
    displayed: int = 0                # boxes actually laid out (placed + side panel)
    panel_items: int = 0
    error_kind: str = ""
    api_ms: float = 0.0
    retry_wait_ms: float = 0.0
    thought_tokens: int = 0
    output_tokens: int = 0
    capture_info: str = ""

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


RSS_ERROR = ""          # why the last memory query failed (shown in Diagnostics instead of a bare "n/a")
_win_fn = None


def _win_rss_mb() -> float:
    """Working-set size via GetProcessMemoryInfo with explicit prototypes.

    v0.2.0 called it without argtypes/restype: the 64-bit pseudo handle returned by GetCurrentProcess was
    truncated to a 32-bit int, the call failed and Diagnostics showed n/a. (Verified only by code reading;
    this path can only run on Windows.)"""
    global _win_fn
    import ctypes
    from ctypes import wintypes

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

    if _win_fn is None:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.GetCurrentProcess.argtypes = []
        fn = getattr(k32, "K32GetProcessMemoryInfo", None)
        if fn is None:
            fn = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
        fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        fn.restype = wintypes.BOOL
        _win_fn = (k32, fn, PMC)
    k32, fn, PMC = _win_fn
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    if not fn(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
        raise OSError(f"GetProcessMemoryInfo failed (error {ctypes.get_last_error()})")
    return pmc.WorkingSetSize / (1024 * 1024)


def process_rss_mb() -> float | None:
    """Resident memory of this process in MB (None if unavailable; see RSS_ERROR)."""
    global RSS_ERROR
    try:
        if sys.platform == "win32":
            value = _win_rss_mb()
        else:
            with open("/proc/self/statm") as fh:
                pages = int(fh.read().split()[1])
            import os
            value = pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
        RSS_ERROR = ""
        return value
    except Exception as exc:
        RSS_ERROR = f"{type(exc).__name__}: {exc}"[:120]
        return None


METRICS = Metrics()
