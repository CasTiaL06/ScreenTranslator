"""Bounded retry with exponential backoff + jitter, honouring Retry-After and cancellation."""
from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass
from typing import Callable, TypeVar

from errors import ErrorKind, TranslationError

T = TypeVar("T")


class CancelToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, seconds: float) -> bool:
        """Sleep up to `seconds`; returns True if cancelled meanwhile."""
        return self._event.wait(max(0.0, seconds))

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise TranslationError(ErrorKind.CANCELLED)


@dataclass(frozen=True)
class RetryPolicy:
    max_extra_attempts: int = 2      # total tries = 1 + 2
    base_delay: float = 0.8
    max_delay: float = 6.0
    total_budget: float = 25.0       # seconds for the whole operation, waits included
    jitter: float = 0.25


def compute_delay(policy: RetryPolicy, attempt_index: int, retry_after: float | None,
                  rng: Callable[[], float] = random.random) -> float:
    if retry_after is not None:
        return max(0.0, retry_after) + rng() * 0.25
    exp = min(policy.max_delay, policy.base_delay * (2 ** attempt_index))
    return exp * (1.0 + rng() * policy.jitter)


def run_with_retry(fn: Callable[[], T], policy: RetryPolicy, cancel: CancelToken | None = None, *,
                   on_retry: Callable[[int, float, TranslationError], None] | None = None,
                   sleep: Callable[[float], object] | None = None,
                   clock: Callable[[], float] = time.monotonic,
                   rng: Callable[[], float] = random.random) -> T:
    cancel = cancel or CancelToken()
    sleep = sleep or cancel.wait
    start = clock()
    attempt = 0
    while True:
        cancel.raise_if_cancelled()
        try:
            return fn()
        except TranslationError as exc:
            if exc.kind is ErrorKind.CANCELLED or not exc.retryable:
                raise
            if attempt >= policy.max_extra_attempts:
                raise
            delay = compute_delay(policy, attempt, exc.retry_after, rng)
            if (clock() - start) + delay > policy.total_budget:
                raise                      # would blow the time budget: give up now
            attempt += 1
            if on_retry:
                on_retry(attempt, delay, exc)
            sleep(delay)
            cancel.raise_if_cancelled()
