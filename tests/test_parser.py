"""Parser coverage for globs, the default regex, and timestamp formats."""

from datetime import UTC, datetime

from log_spike.parser import extract_timestamp, parse_logs


def test_glob_reads_nested_files_and_skips_non_errors() -> None:
    result = parse_logs(["tests/fixtures/**/*.log"])

    assert len(result.files) == 10
    assert "tests/fixtures/nested/parcel-note.log" in result.files
    assert "tests/fixtures/custom-pattern.log" in result.files
    assert any("label missing" in event.line for event in result.events)
    assert all("BOOM" not in event.line for event in result.events)


def test_repeated_glob_reads_a_file_once() -> None:
    result = parse_logs(
        [
            "tests/fixtures/harbor-api.log",
            "tests/fixtures/harbor-api.log",
        ]
    )

    assert result.files == ("tests/fixtures/harbor-api.log",)


def test_missing_path_is_an_empty_scan() -> None:
    result = parse_logs(["tests/fixtures/does-not-exist.log"])

    assert result.files == ()
    assert result.events == ()


def test_default_pattern_matches_error_levels_and_tracebacks() -> None:
    result = parse_logs(["tests/fixtures/harbor-api.log"])

    assert [event.line.split()[0] for event in result.events] == [
        "2024-03-01T12:00:02Z",
        "2024-03-01T12:00:03.456Z",
        "2024-03-01T12:00:04+00:00",
        "2024-03-01T13:00:00+01:00",
        "2024-03-01",
        "Traceback",
    ]
    assert all("WARNING" not in event.line for event in result.events)
    assert all("INFO" not in event.line for event in result.events)
    assert all("RuntimeError" not in event.line for event in result.events)


def test_timestamp_formats() -> None:
    result = parse_logs(["tests/fixtures/harbor-api.log"])
    by_line = {event.line_number: event.timestamp for event in result.events}

    assert by_line[2] == datetime(2024, 3, 1, 12, 0, 2, tzinfo=UTC)
    assert by_line[3] == datetime(2024, 3, 1, 12, 0, 3, 456000, tzinfo=UTC)
    assert by_line[4] == datetime(2024, 3, 1, 12, 0, 4, tzinfo=UTC)
    assert by_line[5] == datetime(2024, 3, 1, 12, 0, 0, tzinfo=UTC)
    assert by_line[7] == datetime(2024, 3, 1, 12, 0, 6, 789000, tzinfo=UTC)
    assert by_line[8] is None


def test_space_separated_timestamp_without_zone_is_utc() -> None:
    parsed = extract_timestamp("2024-03-01 12:00:06,789 ERROR harbor-api job failed")

    assert parsed == datetime(2024, 3, 1, 12, 0, 6, 789000, tzinfo=UTC)


def test_custom_pattern() -> None:
    defaults = parse_logs(["tests/fixtures/custom-pattern.log"])
    custom = parse_logs(["tests/fixtures/custom-pattern.log"], pattern="BOOM")

    assert defaults.events == ()
    assert len(custom.events) == 1
    assert custom.events[0].line == "BOOM harbor-api valve stuck"
    assert custom.events[0].timestamp is None
    assert custom.events[0].line_number == 2


def test_undecodable_bytes_still_match(tmp_path) -> None:
    path = tmp_path / "harbor-api.log"
    path.write_bytes(b"2024-03-01T12:00:01Z ERROR harbor-api bad \xff byte\n")

    result = parse_logs([path.as_posix()])

    assert len(result.events) == 1
    assert "ERROR" in result.events[0].line
    assert result.events[0].timestamp == datetime(2024, 3, 1, 12, 0, 1, tzinfo=UTC)
