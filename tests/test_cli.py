"""CLI exit codes, Markdown on stdout, and optional JSON output."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    src = str(ROOT / "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "log_spike", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_help_lists_the_scan_flags() -> None:
    result = _run(["--help"])

    assert result.returncode == 0
    for flag in (
        "--paths",
        "--pattern",
        "--window",
        "--threshold",
        "--multiplier",
        "--json-out",
        "--fail-on-spike",
    ):
        assert flag in result.stdout


def test_missing_paths_exits_with_usage() -> None:
    result = _run([])

    assert result.returncode == 2


def test_quiet_log_exits_zero_with_or_without_fail_on_spike() -> None:
    path = "tests/fixtures/parcel-gateway-quiet.log"

    plain = _run(["--paths", path])
    failing = _run(["--paths", path, "--fail-on-spike"])

    assert plain.returncode == 0
    assert failing.returncode == 0
    assert "No spike windows." in plain.stdout
    assert "# Log spike report" in failing.stdout


def test_spike_exits_zero_unless_fail_on_spike_is_set(tmp_path: Path) -> None:
    path = "tests/fixtures/parcel-gateway-spike.log"
    json_out = tmp_path / "result.json"

    plain = _run(["--paths", path])
    failing = _run(["--paths", path, "--fail-on-spike", "--json-out", str(json_out)])

    assert plain.returncode == 0
    assert "threshold+multiplier" in plain.stdout
    assert failing.returncode == 1
    assert failing.stdout.startswith("# Log spike report")
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["has_spike"] is True
    assert payload["total_errors"] == 16
    assert payload["files"] == [path]


def test_no_timestamp_fallback_exit_codes() -> None:
    spike = _run(
        [
            "--paths",
            "tests/fixtures/ledger-worker-spike.log",
            "--fail-on-spike",
        ]
    )
    quiet = _run(
        [
            "--paths",
            "tests/fixtures/ledger-worker-quiet.log",
            "--fail-on-spike",
        ]
    )

    assert spike.returncode == 1
    assert "total error count" in spike.stdout
    assert quiet.returncode == 0
    assert "| 3 | 10 | no |" in quiet.stdout


def test_window_and_multiplier_flags_change_the_decision() -> None:
    path = "tests/fixtures/parcel-gateway-quiet.log"

    widened = _run(["--paths", path, "--window", "3600", "--fail-on-spike"])
    sensitive = _run(["--paths", path, "--multiplier", "1", "--fail-on-spike"])

    assert widened.returncode == 1
    assert sensitive.returncode == 1


def test_pattern_flag_selects_matching_lines() -> None:
    path = "tests/fixtures/custom-pattern.log"

    default = _run(["--paths", path, "--threshold", "1", "--fail-on-spike"])
    custom = _run(
        ["--paths", path, "--pattern", "BOOM", "--threshold", "1", "--fail-on-spike"]
    )

    assert default.returncode == 0
    assert custom.returncode == 1


def test_invalid_pattern_and_window_exit_two() -> None:
    pattern = _run(["--paths", "tests/fixtures/harbor-api.log", "--pattern", "["])
    window = _run(["--paths", "tests/fixtures/harbor-api.log", "--window", "0"])

    assert pattern.returncode == 2
    assert "invalid pattern" in pattern.stderr
    assert window.returncode == 2
    assert "window" in window.stderr
