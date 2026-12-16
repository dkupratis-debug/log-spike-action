"""Read log files and keep lines that look like errors."""

from __future__ import annotations

import glob
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_PATTERN = r"ERROR|CRITICAL|Traceback|FATAL"

# ISO 8601 (T or space) and "YYYY-MM-DD HH:MM:SS", with an optional fraction
# and an optional Z or ±HH:MM offset.
TIMESTAMP_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:\d{2})?"
)


@dataclass(frozen=True)
class ErrorEvent:
    """One log line that matched the error pattern."""

    path: str
    line_number: int
    line: str
    timestamp: datetime | None


@dataclass(frozen=True)
class ParseResult:
    """Files that were read and the error lines found in them."""

    files: tuple[str, ...]
    events: tuple[ErrorEvent, ...]
    pattern: str


def extract_timestamp(line: str) -> datetime | None:
    """Return the first timestamp on ``line``, as UTC, or ``None``."""

    match = TIMESTAMP_RE.search(line)
    if match is None:
        return None
    # 3.11 fromisoformat rejects a trailing Z and a comma before fractions.
    text = match.group(0).replace(",", ".").replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def parse_logs(
    patterns: Sequence[str],
    pattern: str = DEFAULT_PATTERN,
) -> ParseResult:
    """Read every file matched by ``patterns`` and collect error lines.

    ``pattern`` is a regular expression searched against each line. Paths that
    are directories, or globs that match nothing, contribute no events.
    """

    regex = re.compile(pattern)
    files = _log_files(patterns)
    events: list[ErrorEvent] = []
    for path_text in files:
        events.extend(_read_file(Path(path_text), path_text, regex))
    return ParseResult(files=tuple(files), events=tuple(events), pattern=pattern)


def _log_files(patterns: Sequence[str]) -> list[str]:
    chosen: dict[Path, str] = {}
    for pattern in patterns:
        for match in glob.glob(pattern, recursive=True):
            path = Path(match)
            if not path.is_file():
                continue
            chosen.setdefault(path.resolve(), path.as_posix())
    return [chosen[key] for key in sorted(chosen, key=lambda item: chosen[item])]


def _read_file(path: Path, path_text: str, regex: re.Pattern[str]) -> list[ErrorEvent]:
    events: list[ErrorEvent] = []
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line_number, raw in enumerate(handle, start=1):
            line = raw.rstrip("\n\r")
            if regex.search(line) is None:
                continue
            events.append(
                ErrorEvent(
                    path=path_text,
                    line_number=line_number,
                    line=line,
                    timestamp=extract_timestamp(line),
                )
            )
    return events
