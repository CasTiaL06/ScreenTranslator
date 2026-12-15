"""In-memory LRU translation cache. Never persisted to disk (screen text can be sensitive)."""
from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import NamedTuple


class CacheKey(NamedTuple):
    provider: str
    model: str
    source: str       # "auto" or a language code
    target: str
    options: str      # prompt/schema version etc. - anything that changes the output
    text: str


@dataclass(frozen=True)
class CacheEntry:
    translation: str
    needs_translation: bool
    source_language: str
    source_text: str = ""


class TranslationCache:
    def __init__(self, max_entries: int = 2000, max_text_chars: int = 4000) -> None:
        self.max_entries = max(1, int(max_entries))
        self.max_text_chars = max_text_chars
        self._data: OrderedDict[CacheKey, CacheEntry] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.evictions = 0

    def get(self, key: CacheKey) -> CacheEntry | None:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                self.misses += 1
                return None
            self._data.move_to_end(key)
            self.hits += 1
            return entry

    def put(self, key: CacheKey, entry: CacheEntry) -> bool:
        """Only complete, valid results are stored. Returns False if rejected."""
        if not key.text.strip() or len(key.text) > self.max_text_chars:
            return False
        if entry.needs_translation and not entry.translation.strip():
            return False
        with self._lock:
            self._data[key] = entry
            self._data.move_to_end(key)
            while len(self._data) > self.max_entries:
                self._data.popitem(last=False)
                self.evictions += 1
        return True

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self.hits = self.misses = self.evictions = 0

    def resize(self, max_entries: int) -> None:
        with self._lock:
            self.max_entries = max(1, int(max_entries))
            while len(self._data) > self.max_entries:
                self._data.popitem(last=False)
                self.evictions += 1

    def stats(self) -> dict:
        with self._lock:
            total = self.hits + self.misses
            return {"entries": len(self._data), "max_entries": self.max_entries,
                    "hits": self.hits, "misses": self.misses, "evictions": self.evictions,
                    "hit_rate": (self.hits / total) if total else 0.0}
