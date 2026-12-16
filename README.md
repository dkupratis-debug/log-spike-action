# log-spike-action

Scans CI log files for bursts of errors and prints a Markdown summary with totals, the most common error types, and any spike windows.

**Status:** work in progress. The Action wrapper is coming next.

The runtime is Python 3.11 or newer and the standard library only. `python -m log_spike` reads logs that match a glob, keeps lines that match an error regex, and flags a time window whose error count is at least `--threshold` or at least `--multiplier` times the median of the earlier windows. Logs with no timestamps are compared to `--threshold` as a single total.

## Run the CLI

```bash
python -m pip install -e .
python -m pip install -r requirements-dev.txt
python -m log_spike --paths 'logs/**/*.log' --pattern 'ERROR|CRITICAL|Traceback|FATAL' --window 60 --threshold 10 --multiplier 3
```

`--json-out results.json` writes the same result as JSON. The process exits 1 when a spike is found only if `--fail-on-spike` is set.

## Tests

```bash
ruff check .
pytest
```

GitHub Actions runs both on Python 3.11 and 3.12 for pushes and pull requests.

## License

Released under the [MIT License](LICENSE).
