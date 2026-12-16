"""Composite-action entry point: CLI args, job summary, and outputs."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from log_spike.action import (
    _DEFAULT_MULTIPLIER,
    _DEFAULT_THRESHOLD,
    _DEFAULT_WINDOW,
    main,
)
from log_spike.parser import DEFAULT_PATTERN

ROOT = Path(__file__).resolve().parents[1]


def test_action_yml_matches_cli_defaults_and_wiring() -> None:
    text = (ROOT / "action.yml").read_text(encoding="utf-8")

    assert "using: composite" in text
    assert "python -m log_spike.action" in text
    assert "actions/setup-python@v5" in text
    assert f'default: "{DEFAULT_PATTERN}"' in text
    assert f'default: "{_DEFAULT_WINDOW}"' in text
    assert f'default: "{_DEFAULT_THRESHOLD}"' in text
    assert f'default: "{_DEFAULT_MULTIPLIER}"' in text
    for key in (
        "INPUT_PATH:",
        "INPUT_PATTERN:",
        "INPUT_WINDOW:",
        "INPUT_THRESHOLD:",
        "INPUT_MULTIPLIER:",
        "INPUT_FAIL_ON_SPIKE:",
        "INPUT_REPORT_PATH:",
        "INPUT_JSON_PATH:",
    ):
        assert key in text
    for name in ("spike-count:", "report-path:", "has-spike:"):
        assert name in text


def test_spike_sample_publishes_summary_report_and_count(tmp_path: Path) -> None:
    code, outputs, summary = _run(tmp_path, path="examples/logs/api-spike.log")

    report = Path(outputs["report-path"]).read_text(encoding="utf-8")
    assert code == 0
    assert outputs["spike-count"] == "1"
    assert outputs["has-spike"] == "true"
    assert summary == report
    assert summary.startswith(
        "Scanned `examples/logs/api-spike.log` with pattern "
        f"`{DEFAULT_PATTERN}`.\n\n# Log spike report\n"
    )
    assert "| Spike windows | 1 |" in summary
    assert "threshold+multiplier" in summary
    assert "| Threshold | 10 |" in summary
    assert "| Window | 60s |" in summary


def test_fail_on_spike_exits_one_after_writing_the_summary(tmp_path: Path) -> None:
    code, outputs, summary = _run(
        tmp_path,
        path="examples/logs/api-spike.log",
        fail_on_spike="true",
    )

    assert code == 1
    assert outputs["spike-count"] == "1"
    assert outputs["has-spike"] == "true"
    assert "threshold+multiplier" in summary
    assert Path(outputs["report-path"]).is_file()


def test_quiet_sample_stays_green_when_fail_on_spike_is_set(tmp_path: Path) -> None:
    code, outputs, summary = _run(
        tmp_path,
        path="examples/logs/api-quiet.log",
        fail_on_spike="FALSE",
    )

    assert code == 0
    assert outputs["spike-count"] == "0"
    assert outputs["has-spike"] == "false"
    assert "No spike windows." in summary


def test_multiline_paths_and_globs_scan_every_match(tmp_path: Path) -> None:
    listed_dir = tmp_path / "listed"
    glob_dir = tmp_path / "globbed"
    listed_dir.mkdir()
    glob_dir.mkdir()
    listed, listed_outputs, listed_summary = _run(
        listed_dir,
        path="examples/logs/api-spike.log\nexamples/logs/api-quiet.log\n",
    )
    globbed, _, glob_summary = _run(glob_dir, path="examples/logs/*.log")

    assert listed == 0
    assert listed_outputs["has-spike"] == "true"
    assert "| Files scanned | 2 |" in listed_summary
    assert globbed == 0
    assert "| Files scanned | 2 |" in glob_summary


def test_unmatched_glob_is_a_successful_empty_scan(tmp_path: Path) -> None:
    code, outputs, summary = _run(tmp_path, path="examples/logs/missing-*.log")

    assert code == 0
    assert outputs["spike-count"] == "0"
    assert outputs["has-spike"] == "false"
    assert "No files matched `examples/logs/missing-*.log`" in summary
    assert "| Files scanned | 0 |" in summary


def test_custom_report_and_json_paths(tmp_path: Path) -> None:
    report = tmp_path / "custom" / "report.md"
    json_out = tmp_path / "custom" / "result.json"

    code, outputs, _ = _run(
        tmp_path,
        path="examples/logs/api-spike.log",
        report_path=str(report),
        json_path=str(json_out),
    )

    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert code == 0
    assert outputs["report-path"] == str(report)
    assert report.read_text(encoding="utf-8").startswith("Scanned ")
    assert payload["has_spike"] is True
    assert payload["spikes"][0]["reason"] == "threshold+multiplier"


def test_relative_report_path_is_resolved_in_the_workspace(tmp_path: Path) -> None:
    code, outputs, _ = _run(
        tmp_path,
        workspace=tmp_path,
        path=str(ROOT / "examples/logs/api-spike.log"),
        report_path="out/report.md",
    )

    report = tmp_path / "out" / "report.md"
    assert code == 0
    assert Path(outputs["report-path"]) == report
    assert "sample-api request timeout" in report.read_text(encoding="utf-8")


def test_summary_keeps_earlier_job_text(tmp_path: Path) -> None:
    (tmp_path / "summary.md").write_text(
        "## Build\n\nInstalled dependencies.\n",
        encoding="utf-8",
    )

    code, _, summary = _run(tmp_path, path="examples/logs/api-quiet.log")

    assert code == 0
    assert summary.startswith("## Build\n\nInstalled dependencies.\n\nScanned ")
    assert "# Log spike report" in summary


def test_long_file_list_is_truncated_in_the_intro(tmp_path: Path) -> None:
    folder = tmp_path / "many"
    folder.mkdir()
    for index in range(21):
        (folder / f"{index:02}.log").write_text("INFO ok\n", encoding="utf-8")

    code, outputs, summary = _run(tmp_path, path=str(folder / "*.log"))

    assert code == 0
    assert outputs["spike-count"] == "0"
    assert "and 1 more file," in summary
    assert "| Files scanned | 21 |" in summary


def test_window_threshold_and_pattern_are_forwarded(tmp_path: Path) -> None:
    widened_dir = tmp_path / "widened"
    custom_dir = tmp_path / "custom"
    widened_dir.mkdir()
    custom_dir.mkdir()
    widened, widened_outputs, _ = _run(
        widened_dir,
        path="tests/fixtures/parcel-gateway-quiet.log",
        window="3600",
        fail_on_spike="true",
    )
    custom, _, custom_summary = _run(
        custom_dir,
        path="tests/fixtures/custom-pattern.log",
        pattern="BOOM",
        threshold="1",
        fail_on_spike="true",
    )

    assert widened == 1
    assert widened_outputs["spike-count"] != "0"
    assert custom == 1
    assert "with pattern `BOOM`." in custom_summary


def test_timestamp_free_log_counts_one_spike(tmp_path: Path) -> None:
    code, outputs, summary = _run(
        tmp_path,
        path="tests/fixtures/ledger-worker-spike.log",
        fail_on_spike="true",
    )

    assert code == 1
    assert outputs["spike-count"] == "1"
    assert "total error count" in summary


def test_usage_errors_do_not_publish_a_report(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing, missing_outputs, missing_summary = _run(tmp_path)
    blank, _, blank_summary = _run(tmp_path, path=" \n")
    bad_flag, _, flag_summary = _run(
        tmp_path,
        path="examples/logs/api-quiet.log",
        fail_on_spike="maybe",
    )
    bad_window, _, window_summary = _run(
        tmp_path,
        path="examples/logs/api-quiet.log",
        window="0",
    )
    bad_pattern, _, pattern_summary = _run(
        tmp_path,
        path="examples/logs/api-quiet.log",
        pattern="[",
    )
    captured = capsys.readouterr()

    assert missing == 2
    assert missing_outputs == {}
    assert missing_summary == ""
    assert blank == 2
    assert blank_summary == ""
    assert bad_flag == 2
    assert "true or false" in captured.err
    assert flag_summary == ""
    assert bad_window == 2
    assert window_summary == ""
    assert bad_pattern == 2
    assert pattern_summary == ""
    assert "invalid pattern" in captured.err


def test_missing_github_files_exit_two_without_scanning(tmp_path: Path) -> None:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("INPUT_") or key in {"GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"}:
            del env[key]
    env["INPUT_PATH"] = "examples/logs/api-spike.log"
    env["GITHUB_WORKSPACE"] = str(ROOT)
    env["RUNNER_TEMP"] = str(tmp_path)

    assert main(env) == 2
    assert list(tmp_path.rglob("report-*.md")) == []


def test_module_entrypoint_writes_the_summary(tmp_path: Path) -> None:
    summary = tmp_path / "summary.md"
    output = tmp_path / "output.txt"
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("INPUT_"):
            del env[key]
    env["PYTHONPATH"] = str(ROOT / "src")
    env["GITHUB_WORKSPACE"] = str(ROOT)
    env["GITHUB_STEP_SUMMARY"] = str(summary)
    env["GITHUB_OUTPUT"] = str(output)
    env["RUNNER_TEMP"] = str(tmp_path / "runner")
    env["INPUT_PATH"] = "examples/logs/api-spike.log"

    result = subprocess.run(
        [sys.executable, "-m", "log_spike.action"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout.startswith("Scanned `examples/logs/api-spike.log`")
    assert summary.read_text(encoding="utf-8") == result.stdout
    assert _parse_output(output)["spike-count"] == "1"


def _run(
    tmp_path: Path,
    *,
    workspace: Path | None = None,
    **inputs: str,
) -> tuple[int, dict[str, str], str]:
    summary = tmp_path / "summary.md"
    output = tmp_path / "output.txt"
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("INPUT_") or key in {
            "GITHUB_OUTPUT",
            "GITHUB_STEP_SUMMARY",
            "GITHUB_WORKSPACE",
            "RUNNER_TEMP",
        }:
            del env[key]
    env["GITHUB_WORKSPACE"] = str(workspace or ROOT)
    env["GITHUB_STEP_SUMMARY"] = str(summary)
    env["GITHUB_OUTPUT"] = str(output)
    env["RUNNER_TEMP"] = str(tmp_path / "runner")
    names = {
        "path": "INPUT_PATH",
        "pattern": "INPUT_PATTERN",
        "window": "INPUT_WINDOW",
        "threshold": "INPUT_THRESHOLD",
        "multiplier": "INPUT_MULTIPLIER",
        "fail_on_spike": "INPUT_FAIL_ON_SPIKE",
        "report_path": "INPUT_REPORT_PATH",
        "json_path": "INPUT_JSON_PATH",
    }
    for key, value in inputs.items():
        env[names[key]] = value

    code = main(env)
    outputs = _parse_output(output) if output.is_file() else {}
    text = summary.read_text(encoding="utf-8") if summary.is_file() else ""
    return code, outputs, text


def _parse_output(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    parsed: dict[str, str] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line:
            index += 1
            continue
        if "<<" in line:
            key, delimiter = line.split("<<", 1)
            index += 1
            body: list[str] = []
            while index < len(lines) and lines[index] != delimiter:
                body.append(lines[index])
                index += 1
            parsed[key] = "\n".join(body)
            index += 1
            continue
        if "=" in line:
            key, value = line.split("=", 1)
            parsed[key] = value
        index += 1
    return parsed
