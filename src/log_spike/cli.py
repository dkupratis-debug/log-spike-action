"""Command-line interface for ``python -m log_spike``."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from log_spike.detector import detect_spikes
from log_spike.parser import DEFAULT_PATTERN, parse_logs
from log_spike.report import build_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="log_spike",
        description="Scan log files for error spikes and print a Markdown summary.",
    )
    parser.add_argument(
        "--paths",
        action="append",
        required=True,
        metavar="GLOB",
        help="Glob of log files to scan. Repeat to add another glob.",
    )
    parser.add_argument(
        "--pattern",
        default=DEFAULT_PATTERN,
        help=f"Regex that marks an error line (default: {DEFAULT_PATTERN})",
    )
    parser.add_argument(
        "--window",
        type=int,
        default=60,
        help="Window size in seconds (default: 60).",
    )
    parser.add_argument(
        "--threshold",
        type=int,
        default=10,
        help="Count at or above this value is a spike (default: 10).",
    )
    parser.add_argument(
        "--multiplier",
        type=float,
        default=3.0,
        help="Multiple of the earlier-window median that flags a spike (default: 3).",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        help="Write the JSON result to this path.",
    )
    parser.add_argument(
        "--fail-on-spike",
        action="store_true",
        help="Exit 1 when a spike is found.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Print a Markdown report and return the process exit code."""

    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        parsed = parse_logs(args.paths, args.pattern)
        detection = detect_spikes(
            parsed.events,
            window_seconds=args.window,
            threshold=args.threshold,
            multiplier=args.multiplier,
        )
        report = build_report(parsed, detection)
    except re.error as exc:
        print(f"log_spike: invalid pattern: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"log_spike: {exc}", file=sys.stderr)
        return 2

    sys.stdout.write(report.markdown())
    if args.json_out is not None:
        try:
            args.json_out.write_text(report.json_text(), encoding="utf-8")
        except OSError as exc:
            print(f"log_spike: {exc}", file=sys.stderr)
            return 2
    if args.fail_on_spike and report.has_spike:
        return 1
    return 0
