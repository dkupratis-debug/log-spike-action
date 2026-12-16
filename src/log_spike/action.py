"""GitHub Actions entry point for the composite action.

``python -m log_spike.action`` reads ``INPUT_*`` variables, runs
``python -m log_spike``, and publishes the Markdown report. The job summary
and ``report-path`` output are that report plus a line naming the files and
pattern. Spike totals come from the CLI's JSON result.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from log_spike.detector import (
    DEFAULT_MULTIPLIER,
    DEFAULT_THRESHOLD,
    DEFAULT_WINDOW_SECONDS,
)
from log_spike.parser import DEFAULT_PATTERN

_FILE_LIST_LIMIT = 20
_TRUE = {"true"}
_FALSE = {"false"}

_DEFAULT_WINDOW = str(DEFAULT_WINDOW_SECONDS)
_DEFAULT_THRESHOLD = str(DEFAULT_THRESHOLD)
_DEFAULT_MULTIPLIER = (
    str(int(DEFAULT_MULTIPLIER))
    if DEFAULT_MULTIPLIER == int(DEFAULT_MULTIPLIER)
    else str(DEFAULT_MULTIPLIER)
)


def main(env: Mapping[str, str] | None = None) -> int:
    """Run one scan and return the process exit code."""

    source = os.environ if env is None else env
    try:
        inputs = _inputs_from_env(source)
    except ValueError as exc:
        print(f"log_spike: {exc}", file=sys.stderr)
        return 2
    return _execute(inputs, source)


def _inputs_from_env(env: Mapping[str, str]) -> _Inputs:
    raw_pattern = env.get("INPUT_PATTERN")
    pattern = raw_pattern if raw_pattern else DEFAULT_PATTERN
    return _Inputs(
        paths=_paths(env.get("INPUT_PATH")),
        pattern=pattern,
        window=_or_default(env.get("INPUT_WINDOW"), _DEFAULT_WINDOW),
        threshold=_or_default(env.get("INPUT_THRESHOLD"), _DEFAULT_THRESHOLD),
        multiplier=_or_default(env.get("INPUT_MULTIPLIER"), _DEFAULT_MULTIPLIER),
        fail_on_spike=_parse_bool("fail-on-spike", env.get("INPUT_FAIL_ON_SPIKE")),
        report_path=_optional_text(env.get("INPUT_REPORT_PATH")),
        json_path=_optional_text(env.get("INPUT_JSON_PATH")),
    )


def _execute(inputs: _Inputs, env: Mapping[str, str]) -> int:
    summary_path = env.get("GITHUB_STEP_SUMMARY", "")
    output_path = env.get("GITHUB_OUTPUT", "")
    if not summary_path or not output_path:
        print(
            "log_spike: GITHUB_STEP_SUMMARY and GITHUB_OUTPUT must be set",
            file=sys.stderr,
        )
        return 2

    workspace = _workspace(env)
    if not workspace.is_dir():
        print(f"log_spike: workspace does not exist: {workspace}", file=sys.stderr)
        return 2

    runner_dir = _runner_dir(env)
    stamp = uuid.uuid4().hex
    report_file = (
        _resolve(inputs.report_path, workspace)
        if inputs.report_path is not None
        else runner_dir / f"report-{stamp}.md"
    )
    json_file = (
        _resolve(inputs.json_path, workspace)
        if inputs.json_path is not None
        else runner_dir / f"result-{stamp}.json"
    )
    report_file.parent.mkdir(parents=True, exist_ok=True)
    json_file.parent.mkdir(parents=True, exist_ok=True)

    result = subprocess.run(
        [sys.executable, "-m", "log_spike", *_cli_args(inputs, json_file)],
        cwd=workspace,
        env=_child_env(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode not in (0, 1):
        _write_stream(result.stdout, sys.stdout)
        _write_stream(result.stderr, sys.stderr)
        return result.returncode if result.returncode else 2
    _write_stream(result.stderr, sys.stderr)

    try:
        payload = json.loads(json_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"log_spike: could not read the scan result: {exc}", file=sys.stderr)
        return 2
    spikes = payload.get("spikes") if isinstance(payload, dict) else None
    has_spike = payload.get("has_spike") if isinstance(payload, dict) else None
    if not isinstance(payload, dict) or not isinstance(spikes, list):
        print("log_spike: scan result is missing spike data", file=sys.stderr)
        return 2
    if not isinstance(has_spike, bool):
        print("log_spike: scan result is missing spike data", file=sys.stderr)
        return 2

    report = _report_text(result.stdout, payload, inputs)
    report_file.write_text(report, encoding="utf-8")
    _append_summary(Path(summary_path), report)
    _write_stream(report, sys.stdout)
    _write_outputs(
        Path(output_path),
        {
            "spike-count": str(len(spikes)),
            "report-path": str(report_file),
            "has-spike": "true" if has_spike else "false",
        },
    )
    if inputs.fail_on_spike and has_spike:
        return 1
    if result.returncode != 0:
        return result.returncode
    return 0


@dataclass(frozen=True)
class _Inputs:
    paths: tuple[str, ...]
    pattern: str
    window: str
    threshold: str
    multiplier: str
    fail_on_spike: bool
    report_path: str | None
    json_path: str | None


def _paths(raw: str | None) -> tuple[str, ...]:
    if raw is None:
        raise ValueError("path is required")
    paths = tuple(line.strip() for line in raw.splitlines() if line.strip())
    if not paths:
        raise ValueError("path is required")
    return paths


def _or_default(raw: str | None, default: str) -> str:
    if raw is None:
        return default
    text = raw.strip()
    return text if text else default


def _optional_text(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = raw.strip()
    return text or None


def _parse_bool(name: str, raw: str | None) -> bool:
    if raw is None or raw.strip() == "":
        return False
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ValueError(f"{name} must be true or false")


def _cli_args(inputs: _Inputs, json_file: Path) -> list[str]:
    args: list[str] = []
    for path in inputs.paths:
        args.append(f"--paths={path}")
    args.append(f"--pattern={inputs.pattern}")
    args.extend(
        [
            f"--window={inputs.window}",
            f"--threshold={inputs.threshold}",
            f"--multiplier={inputs.multiplier}",
            f"--json-out={json_file}",
        ]
    )
    if inputs.fail_on_spike:
        args.append("--fail-on-spike")
    return args


def _child_env(env: Mapping[str, str]) -> dict[str, str]:
    child = dict(env)
    src = str(Path(__file__).resolve().parents[1])
    current = child.get("PYTHONPATH", "")
    entries = [entry for entry in current.split(os.pathsep) if entry]
    if src not in entries:
        entries.insert(0, src)
    child["PYTHONPATH"] = os.pathsep.join(entries)
    return child


def _workspace(env: Mapping[str, str]) -> Path:
    raw = env.get("GITHUB_WORKSPACE", "")
    if raw:
        return Path(raw)
    return Path.cwd()


def _resolve(path: str, workspace: Path) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate
    return workspace / candidate


def _runner_dir(env: Mapping[str, str]) -> Path:
    raw = env.get("RUNNER_TEMP", "")
    root = Path(raw) if raw else Path(tempfile.gettempdir())
    path = root / "log-spike"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_stream(text: str, stream: TextIO) -> None:
    if not text:
        return
    stream.write(text)
    if not text.endswith("\n"):
        stream.write("\n")


def _report_text(stdout: str, payload: Mapping[str, object], inputs: _Inputs) -> str:
    body = stdout if stdout.endswith("\n") else f"{stdout}\n"
    return _intro(payload, inputs) + body


def _intro(payload: Mapping[str, object], inputs: _Inputs) -> str:
    pattern = payload.get("pattern", inputs.pattern)
    pattern_text = pattern if isinstance(pattern, str) else inputs.pattern
    files = payload.get("files")
    if not isinstance(files, list):
        files = list(inputs.paths)
    names = [str(item) for item in files]
    if not names:
        requested = ", ".join(_inline_code(path) for path in inputs.paths)
        pattern_code = _inline_code(pattern_text)
        return f"No files matched {requested} with pattern {pattern_code}.\n\n"
    shown = ", ".join(_inline_code(name) for name in names[:_FILE_LIST_LIMIT])
    extra = len(names) - _FILE_LIST_LIMIT
    if extra > 0:
        label = "file" if extra == 1 else "files"
        return (
            f"Scanned {shown}, and {extra} more {label}, "
            f"with pattern {_inline_code(pattern_text)}.\n\n"
        )
    return f"Scanned {shown} with pattern {_inline_code(pattern_text)}.\n\n"


def _inline_code(value: str) -> str:
    cleaned = value.replace("`", "'")
    return f"`{cleaned}`"


def _append_summary(path: Path, body: str) -> None:
    text = body if body.endswith("\n") else f"{body}\n"
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    prefix = ""
    if existing and not existing.endswith("\n"):
        prefix = "\n\n"
    elif existing and not existing.endswith("\n\n"):
        prefix = "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(prefix + text)


def _write_outputs(path: Path, values: Mapping[str, str]) -> None:
    lines: list[str] = []
    for key, value in values.items():
        delimiter = f"ghadelim_{uuid.uuid4().hex}"
        lines.append(f"{key}<<{delimiter}")
        lines.append(value)
        lines.append(delimiter)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
