"""Normalization and the Markdown and JSON reports."""

import json

from log_spike.detector import detect_spikes
from log_spike.parser import ErrorEvent, ParseResult, parse_logs
from log_spike.report import build_report, normalize_message


def test_normalize_strips_numbers_hex_and_ids() -> None:
    assert (
        normalize_message("2024-03-01T12:00:01Z ERROR harbor-api request 42 failed")
        == "ERROR harbor-api request failed"
    )
    assert (
        normalize_message("ERROR harbor-api token deadbeefcafe1234")
        == "ERROR harbor-api token"
    )
    assert (
        normalize_message("ERROR harbor-api token 0xabc123") == "ERROR harbor-api token"
    )
    assert (
        normalize_message(
            "ERROR harbor-api id 550e8400-e29b-41d4-a716-446655440000 missing"
        )
        == "ERROR harbor-api id missing"
    )


def test_fixture_ids_collapse_to_two_types() -> None:
    parsed = parse_logs(["tests/fixtures/harbor-api-ids.log"])
    report = build_report(parsed, detect_spikes(parsed.events))

    assert [(item.count, item.type) for item in report.error_types] == [
        (3, "ERROR harbor-api request failed token"),
        (1, "CRITICAL harbor-api disk full on volume"),
    ]


def test_markdown_and_json_for_a_spike() -> None:
    parsed = parse_logs(["tests/fixtures/parcel-gateway-spike.log"])
    report = build_report(parsed, detect_spikes(parsed.events))
    text = report.markdown()
    payload = json.loads(report.json_text())

    assert text.startswith("# Log spike report\n")
    assert "| Error lines | 16 |" in text
    assert "| Spike windows | 1 |" in text
    assert "| 16 | ERROR parcel-gateway route timeout |" in text
    assert "2024-03-01T12:02:00+00:00" in text
    assert "threshold+multiplier" in text
    assert payload["has_spike"] is True
    assert payload["used_timestamps"] is True
    assert payload["multiplier"] == 3.0
    assert payload["spikes"] == [
        {
            "start": "2024-03-01T12:02:00+00:00",
            "end": "2024-03-01T12:03:00+00:00",
            "count": 12,
            "baseline_median": 2.0,
            "reason": "threshold+multiplier",
        }
    ]
    assert payload["error_types"] == [
        {"type": "ERROR parcel-gateway route timeout", "count": 16}
    ]


def test_markdown_for_a_quiet_timestamped_log() -> None:
    parsed = parse_logs(["tests/fixtures/parcel-gateway-quiet.log"])
    report = build_report(parsed, detect_spikes(parsed.events))

    assert report.has_spike is False
    assert "No spike windows." in report.markdown()
    assert "| Error lines | 10 |" in report.markdown()


def test_markdown_for_the_no_timestamp_fallback() -> None:
    parsed = parse_logs(["tests/fixtures/ledger-worker-spike.log"])
    report = build_report(parsed, detect_spikes(parsed.events))
    text = report.markdown()

    assert "total error count" in text
    assert "| 10 | 10 | yes |" in text
    assert json.loads(report.json_text())["spikes"][0]["start"] is None


def test_markdown_lists_only_the_top_error_types() -> None:
    labels = [f"{left}{right}" for left in "abc" for right in "abcdefg"]
    events = tuple(
        ErrorEvent(
            path="harbor-api.log",
            line_number=index,
            line=f"ERROR harbor-api kind {label}",
            timestamp=None,
        )
        for index, label in enumerate(labels, start=1)
    )
    parsed = ParseResult(files=("harbor-api.log",), events=events, pattern="ERROR")
    report = build_report(parsed, detect_spikes(events, threshold=100))
    text = report.markdown()

    assert len(report.error_types) == 21
    assert "1 more error types omitted." in text
    assert report.error_types[0].type in text
    assert report.error_types[-1].type not in text
    assert len(json.loads(report.json_text())["error_types"]) == 21
