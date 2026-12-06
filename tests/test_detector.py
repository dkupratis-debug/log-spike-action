"""Spike rules: threshold, multiplier, quiet traffic, and no timestamps."""

import statistics
from datetime import UTC, datetime

import pytest

from log_spike.detector import detect_spikes
from log_spike.parser import ErrorEvent, parse_logs


def _scan(name: str):
    parsed = parse_logs([f"tests/fixtures/{name}"])
    return detect_spikes(parsed.events)


def _event(minute: int, second: int, *, naive: bool = False) -> ErrorEvent:
    timestamp = datetime(2024, 3, 1, 12, minute, second)
    if not naive:
        timestamp = timestamp.replace(tzinfo=UTC)
    return ErrorEvent(
        path="memory.log",
        line_number=1,
        line="ERROR parcel-gateway route timeout",
        timestamp=timestamp,
    )


def test_threshold_and_multiplier_both_flag_a_burst() -> None:
    detection = _scan("parcel-gateway-spike.log")

    assert detection.used_timestamps is True
    assert [window.count for window in detection.windows] == [2, 2, 12]
    assert len(detection.spikes) == 1
    spike = detection.spikes[0]
    assert spike.count == 12
    assert spike.baseline_median == 2.0
    assert spike.reason == "threshold+multiplier"
    assert spike.start == datetime(2024, 3, 1, 12, 2, tzinfo=UTC)
    assert spike.end == datetime(2024, 3, 1, 12, 3, tzinfo=UTC)


def test_multiplier_flags_a_window_below_the_threshold() -> None:
    detection = _scan("parcel-gateway-multiplier.log")

    assert [window.count for window in detection.windows] == [2, 2, 8]
    assert len(detection.spikes) == 1
    spike = detection.spikes[0]
    assert spike.count == 8
    assert spike.baseline_median == 2.0
    assert spike.reason == "multiplier"


def test_first_window_uses_only_the_threshold() -> None:
    detection = _scan("parcel-gateway-threshold.log")

    assert len(detection.windows) == 1
    assert detection.windows[0].count == 10
    spike = detection.spikes[0]
    assert spike.reason == "threshold"
    assert spike.baseline_median is None
    assert spike.start == datetime(2024, 3, 1, 12, 0, tzinfo=UTC)


def test_steady_rate_is_not_a_spike_even_when_the_total_hits_the_threshold() -> None:
    detection = _scan("parcel-gateway-quiet.log")

    assert detection.total_errors == 10
    assert [window.count for window in detection.windows] == [2, 2, 3, 3]
    assert detection.spikes == ()


def test_no_timestamps_fall_back_to_the_total_count() -> None:
    spiked = _scan("ledger-worker-spike.log")
    quiet = _scan("ledger-worker-quiet.log")

    assert spiked.used_timestamps is False
    assert spiked.windows == ()
    assert spiked.spikes[0].reason == "total_count"
    assert spiked.spikes[0].count == 10
    assert spiked.spikes[0].start is None
    assert spiked.spikes[0].baseline_median is None

    assert quiet.used_timestamps is False
    assert quiet.total_errors == 3
    assert quiet.spikes == ()


def test_empty_input_is_not_a_spike() -> None:
    detection = detect_spikes(())

    assert detection.total_errors == 0
    assert detection.spikes == ()
    assert detection.used_timestamps is False


def test_gap_does_not_pull_the_median_down_to_zero() -> None:
    events = [
        _event(0, 1),
        _event(0, 2),
        *[_event(5, second) for second in range(1, 10)],
    ]

    detection = detect_spikes(events)

    assert [window.count for window in detection.windows] == [2, 9]
    assert detection.spikes[0].baseline_median == 2.0
    assert detection.spikes[0].reason == "multiplier"
    assert detection.spikes[0].count == 9


def test_threshold_still_flags_when_the_window_is_below_the_multiplier() -> None:
    events = [
        *[_event(0, second) for second in range(1, 5)],
        *[_event(1, second) for second in range(1, 11)],
    ]

    detection = detect_spikes(events)

    assert len(detection.spikes) == 1
    assert detection.spikes[0].count == 10
    assert detection.spikes[0].baseline_median == 4.0
    assert detection.spikes[0].reason == "threshold"


def test_running_median_matches_statistics_median() -> None:
    counts = [1, 4, 2, 9, 3, 3, 8, 1, 5, 7, 2, 6]
    events = [
        _event(minute, second)
        for minute, count in enumerate(counts)
        for second in range(count)
    ]

    detection = detect_spikes(events, threshold=10_000, multiplier=0)

    assert [spike.baseline_median for spike in detection.spikes] == [
        float(statistics.median(counts[:index])) for index in range(1, len(counts))
    ]


def test_even_number_of_earlier_windows_uses_the_averaged_median() -> None:
    events = [
        _event(0, 1),
        *[_event(1, second) for second in range(1, 3)],
        *[_event(2, second) for second in range(1, 6)],
    ]

    detection = detect_spikes(events)

    assert [window.count for window in detection.windows] == [1, 2, 5]
    assert detection.spikes[0].baseline_median == 1.5
    assert detection.spikes[0].reason == "multiplier"


def test_window_boundary_belongs_to_the_later_window() -> None:
    events = [_event(0, 59), _event(1, 0)]

    detection = detect_spikes(events)

    assert [window.start for window in detection.windows] == [
        datetime(2024, 3, 1, 12, 0, tzinfo=UTC),
        datetime(2024, 3, 1, 12, 1, tzinfo=UTC),
    ]


def test_naive_timestamps_are_read_as_utc() -> None:
    events = [_event(0, second, naive=True) for second in range(1, 11)]
    detection = detect_spikes(events)

    assert detection.windows[0].start == datetime(2024, 3, 1, 12, 0, tzinfo=UTC)
    assert detection.spikes[0].reason == "threshold"


def test_mixed_lines_use_windows_for_the_timestamped_ones() -> None:
    plain = ErrorEvent(
        "memory.log",
        1,
        "ERROR ledger-worker could not post entry",
        None,
    )
    events = [plain] * 9 + [_event(0, 1)]

    detection = detect_spikes(events)

    assert detection.used_timestamps is True
    assert detection.total_errors == 10
    assert detection.windows[0].count == 1
    assert detection.spikes == ()


def test_invalid_settings_are_rejected() -> None:
    with pytest.raises(ValueError, match="window"):
        detect_spikes((), window_seconds=0)
    with pytest.raises(ValueError, match="threshold"):
        detect_spikes((), threshold=-1)
    with pytest.raises(ValueError, match="multiplier"):
        detect_spikes((), multiplier=-0.1)
