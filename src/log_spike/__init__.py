"""Scan log files for error spikes."""

__version__ = "0.1.0"

from log_spike.detector import detect_spikes
from log_spike.parser import parse_logs
from log_spike.report import build_report

__all__ = [
    "__version__",
    "build_report",
    "detect_spikes",
    "parse_logs",
]
