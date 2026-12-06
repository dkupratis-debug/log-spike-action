"""Group error lines into time windows and flag spikes."""

from __future__ import annotations

import heapq
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from log_spike.parser import ErrorEvent

DEFAULT_WINDOW_SECONDS = 60
DEFAULT_THRESHOLD = 10
DEFAULT_MULTIPLIER = 3.0


@dataclass(frozen=True)
class Window:
    """A non-empty bucket of timestamped errors."""

    start: datetime
    end: datetime
    count: int


@dataclass(frozen=True)
class Spike:
    """A window, or a timestamp-free total, that crossed a spike rule.

    ``start`` and ``end`` are ``None`` when the log had no timestamps and the
    total count was compared with the threshold. ``baseline_median`` is the
    median of earlier non-empty windows, and is ``None`` when there are none
    or when the total-count fallback was used.
    """

    start: datetime | None
    end: datetime | None
    count: int
    baseline_median: float | None
    reason: str


@dataclass(frozen=True)
class Detection:
    """Spike decision for one parse result."""

    spikes: tuple[Spike, ...]
    windows: tuple[Window, ...]
    total_errors: int
    used_timestamps: bool
    window_seconds: int
    threshold: int
    multiplier: float


def detect_spikes(
    events: Sequence[ErrorEvent],
    *,
    window_seconds: int = DEFAULT_WINDOW_SECONDS,
    threshold: int = DEFAULT_THRESHOLD,
    multiplier: float = DEFAULT_MULTIPLIER,
) -> Detection:
    """Flag error spikes.

    Timestamped lines are counted in windows of ``window_seconds`` aligned to
    the Unix epoch. A window is a spike when its count is ``>= threshold``, or
    ``>= multiplier`` times the median of earlier non-empty windows. Empty
    windows are left out of that median so a quiet gap does not become a
    baseline of zero. The window under test is not part of its own median.

    When no error line has a timestamp, there is nothing to bucket. The total
    error count is then compared with ``threshold`` alone.
    """

    _validate(window_seconds, threshold, multiplier)
    total = len(events)
    timestamped = [event for event in events if event.timestamp is not None]
    if not timestamped:
        spikes: tuple[Spike, ...] = ()
        if total > 0 and total >= threshold:
            spikes = (
                Spike(
                    start=None,
                    end=None,
                    count=total,
                    baseline_median=None,
                    reason="total_count",
                ),
            )
        return Detection(
            spikes=spikes,
            windows=(),
            total_errors=total,
            used_timestamps=False,
            window_seconds=window_seconds,
            threshold=threshold,
            multiplier=float(multiplier),
        )

    buckets: dict[int, int] = {}
    for event in timestamped:
        timestamp = event.timestamp
        if timestamp is None:
            continue
        key = int(_as_utc(timestamp).timestamp()) // window_seconds
        buckets[key] = buckets.get(key, 0) + 1

    windows: list[Window] = []
    spikes_list: list[Spike] = []
    baseline = _RunningMedian()
    for key in sorted(buckets):
        count = buckets[key]
        start = datetime.fromtimestamp(key * window_seconds, tz=UTC)
        end = start + timedelta(seconds=window_seconds)
        windows.append(Window(start=start, end=end, count=count))
        median = baseline.median()
        reason = _reason(count, threshold, multiplier, median)
        if reason is not None:
            spikes_list.append(
                Spike(
                    start=start,
                    end=end,
                    count=count,
                    baseline_median=median,
                    reason=reason,
                )
            )
        baseline.add(count)

    return Detection(
        spikes=tuple(spikes_list),
        windows=tuple(windows),
        total_errors=total,
        used_timestamps=True,
        window_seconds=window_seconds,
        threshold=threshold,
        multiplier=float(multiplier),
    )


def _validate(window_seconds: int, threshold: int, multiplier: float) -> None:
    if isinstance(window_seconds, bool) or not isinstance(window_seconds, int):
        raise ValueError("window must be a positive number of seconds")
    if window_seconds <= 0:
        raise ValueError("window must be a positive number of seconds")
    if isinstance(threshold, bool) or not isinstance(threshold, int):
        raise ValueError("threshold must be zero or greater")
    if threshold < 0:
        raise ValueError("threshold must be zero or greater")
    if isinstance(multiplier, bool) or not isinstance(multiplier, int | float):
        raise ValueError("multiplier must be zero or greater")
    if multiplier < 0:
        raise ValueError("multiplier must be zero or greater")


class _RunningMedian:
    """Median of the counts added so far.

    Two heaps keep the update at logarithmic cost. The result matches
    ``statistics.median``: the middle value, or the average of the two middle
    values when the count is even.
    """

    def __init__(self) -> None:
        self._low: list[int] = []
        self._high: list[int] = []

    def add(self, value: int) -> None:
        heapq.heappush(self._low, -value)
        heapq.heappush(self._high, -heapq.heappop(self._low))
        if len(self._high) > len(self._low):
            heapq.heappush(self._low, -heapq.heappop(self._high))

    def median(self) -> float | None:
        if not self._low:
            return None
        if len(self._low) > len(self._high):
            return float(-self._low[0])
        return (-self._low[0] + self._high[0]) / 2


def _reason(
    count: int,
    threshold: int,
    multiplier: float,
    baseline: float | None,
) -> str | None:
    reasons: list[str] = []
    if count >= threshold:
        reasons.append("threshold")
    if baseline is not None and count >= multiplier * baseline:
        reasons.append("multiplier")
    if not reasons:
        return None
    return "+".join(reasons)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
