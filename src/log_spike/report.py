"""Normalize error text and render a Markdown and JSON summary."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from log_spike.detector import Detection, Spike
from log_spike.parser import TIMESTAMP_RE, ParseResult

_TOP_LIMIT = 20

_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_HEX_RE = re.compile(r"\b0x[0-9a-fA-F]+\b|\b[0-9a-fA-F]{8,}\b")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
# Punctuation other than a hyphen, then hyphens that are not inside a token.
_LOOSE_PUNCT_RE = re.compile(r"[^\w\s-]+")
_DANGLING_HYPHEN_RE = re.compile(r"(?<!\w)-|-(?!\w)")
_SPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class ErrorTypeCount:
    """How many error lines share one normalized message."""

    type: str
    count: int


@dataclass(frozen=True)
class Report:
    """Summary of one scan."""

    files: tuple[str, ...]
    pattern: str
    total_errors: int
    error_types: tuple[ErrorTypeCount, ...]
    spikes: tuple[Spike, ...]
    used_timestamps: bool
    window_seconds: int
    threshold: int
    multiplier: float

    @property
    def has_spike(self) -> bool:
        return bool(self.spikes)

    def to_dict(self) -> dict[str, object]:
        return {
            "files": list(self.files),
            "pattern": self.pattern,
            "total_errors": self.total_errors,
            "error_types": [
                {"type": item.type, "count": item.count} for item in self.error_types
            ],
            "spikes": [_spike_dict(spike) for spike in self.spikes],
            "has_spike": self.has_spike,
            "used_timestamps": self.used_timestamps,
            "window_seconds": self.window_seconds,
            "threshold": self.threshold,
            "multiplier": self.multiplier,
        }

    def json_text(self) -> str:
        return json.dumps(self.to_dict(), indent=2) + "\n"

    def markdown(self) -> str:
        lines = ["# Log spike report", "", "## Totals", ""]
        lines.extend(
            _table(
                ["Metric", "Value"],
                [
                    ["Files scanned", str(len(self.files))],
                    ["Error lines", str(self.total_errors)],
                    ["Error types", str(len(self.error_types))],
                    ["Spike windows", str(len(self.spikes))],
                    ["Window", f"{self.window_seconds}s"],
                    ["Threshold", str(self.threshold)],
                    ["Multiplier", _format_number(self.multiplier)],
                ],
            )
        )
        lines.extend(["", "## Top error types", ""])
        shown = self.error_types[:_TOP_LIMIT]
        if not shown:
            lines.append("No error lines matched.")
        else:
            lines.extend(
                _table(
                    ["Count", "Error type"],
                    [[str(item.count), item.type] for item in shown],
                    align=["right", "left"],
                )
            )
            hidden = len(self.error_types) - len(shown)
            if hidden:
                lines.extend(["", f"{hidden} more error types omitted."])
        lines.extend(["", "## Spike windows", ""])
        lines.extend(self._spike_section())
        lines.append("")
        return "\n".join(lines)

    def _spike_section(self) -> list[str]:
        if self.total_errors == 0:
            return ["No spike windows."]
        if not self.used_timestamps:
            return [
                "No timestamps were found, so the total error count was used.",
                "",
                *_table(
                    ["Count", "Threshold", "Spike"],
                    [
                        [
                            str(self.total_errors),
                            str(self.threshold),
                            "yes" if self.spikes else "no",
                        ]
                    ],
                    align=["right", "right", "left"],
                ),
            ]
        if not self.spikes:
            return ["No spike windows."]
        return _table(
            ["Start", "End", "Count", "Baseline median", "Reason"],
            [
                [
                    _iso(spike.start),
                    _iso(spike.end),
                    str(spike.count),
                    _format_median(spike.baseline_median),
                    spike.reason,
                ]
                for spike in self.spikes
            ],
            align=["left", "left", "right", "right", "left"],
        )


def normalize_message(line: str) -> str:
    """Collapse a log line to a type by dropping timestamps, ids, hex, and numbers."""

    text = TIMESTAMP_RE.sub(" ", line)
    text = _UUID_RE.sub(" ", text)
    text = _HEX_RE.sub(" ", text)
    text = _NUMBER_RE.sub(" ", text)
    text = _LOOSE_PUNCT_RE.sub(" ", text)
    text = _DANGLING_HYPHEN_RE.sub(" ", text)
    text = _SPACE_RE.sub(" ", text).strip()
    return text or "(empty)"


def build_report(parsed: ParseResult, detection: Detection) -> Report:
    """Rank normalized error types and attach the spike decision."""

    counts: Counter[str] = Counter()
    for event in parsed.events:
        counts[normalize_message(event.line)] += 1
    ranked = tuple(
        ErrorTypeCount(type=name, count=count)
        for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    )
    return Report(
        files=parsed.files,
        pattern=parsed.pattern,
        total_errors=detection.total_errors,
        error_types=ranked,
        spikes=detection.spikes,
        used_timestamps=detection.used_timestamps,
        window_seconds=detection.window_seconds,
        threshold=detection.threshold,
        multiplier=detection.multiplier,
    )


def _spike_dict(spike: Spike) -> dict[str, object]:
    return {
        "start": _iso(spike.start) if spike.start is not None else None,
        "end": _iso(spike.end) if spike.end is not None else None,
        "count": spike.count,
        "baseline_median": spike.baseline_median,
        "reason": spike.reason,
    }


def _iso(value: datetime | None) -> str:
    if value is None:
        return "n/a"
    return value.isoformat()


def _format_number(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return str(value)


def _format_median(value: float | None) -> str:
    if value is None:
        return "n/a"
    return _format_number(value)


def _table(
    headers: list[str],
    rows: list[list[str]],
    *,
    align: list[str] | None = None,
) -> list[str]:
    kinds = align or ["left"] * len(headers)
    separators = ["---:" if kind == "right" else "---" for kind in kinds]
    lines = [
        "| " + " | ".join(_cell(header) for header in headers) + " |",
        "| " + " | ".join(separators) + " |",
    ]
    lines.extend(
        "| " + " | ".join(_cell(column) for column in row) + " |" for row in rows
    )
    return lines


def _cell(value: object) -> str:
    text = str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")
    return text
