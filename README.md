# log-spike-action

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![CI](https://github.com/dkupratis-debug/log-spike-action/actions/workflows/ci.yml/badge.svg)](https://github.com/dkupratis-debug/log-spike-action/actions/workflows/ci.yml)

Scans log files for bursts of errors and appends a Markdown report to the GitHub Actions job summary.

A long CI log hides a short burst. The action keeps lines that match an error regex, counts timestamped lines in fixed windows, and flags a window whose count reaches a threshold or jumps to a multiple of the median of the earlier windows. The table lands on the job summary, next to the run.

Logs with no timestamps have nothing to bucket. The action then compares the total error count with the threshold.

The scanner is the `log_spike` CLI. It uses Python 3.11 or newer and the standard library only. The composite action in `action.yml` runs that CLI.

## Demo

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/demo-poster.png">
  <img src="docs/demo.gif" alt="Terminal recording of python -m log_spike --paths examples/logs/api-spike.log. The scanner prints a Markdown report with 16 error lines, 2 error types, and 1 spike window from 2024-03-01T12:02:00+00:00 to 2024-03-01T12:03:00+00:00: count 12, baseline median 2, reason threshold+multiplier.">
</picture>

The clip is a local run of that command on [`examples/logs/api-spike.log`](examples/logs/api-spike.log). The tables are the scanner's standard output from that run.

## Quick start

Release `v1` is available, and this repository has no GitHub Marketplace listing. From another repository, use `@v1`, or pin a full commit SHA for extra safety:

```yaml
name: Scan error spikes

on: [push]

permissions:
  contents: read

jobs:
  spikes:
    runs-on: ubuntu-latest
    steps:
      - name: Check out repository
        uses: actions/checkout@v4

      - name: Scan logs for error spikes
        id: spikes
        uses: dkupratis-debug/log-spike-action@v1
        with:
          path: logs/**/*.log

      - name: Show the spike count
        run: echo "spikes=${{ steps.spikes.outputs.spike-count }}"
```

To pin a full commit SHA instead of `@v1`, replace `@v1` with a commit from this repository, and point `path` at log files the job has already checked out or written. Checkout is required only so those files are in the workspace. The action's own code is fetched by `uses`.

In this repository, [`.github/workflows/example.yml`](.github/workflows/example.yml) checks out the tree and uses `uses: ./`, which runs the action from the working copy. That workflow is what CI runs for the sample logs.

Set `fail-on-spike` to `true` when a spike should fail the step. The default is `false`: the report is still written, and the step stays green. With `fail-on-spike: true`, the step exits 1 after it writes the summary and the outputs.

`has-spike` is the string `true` or `false`. A later step can use `if: steps.spikes.outputs.has-spike == 'true'`.

To scan more than one glob, put one per line:

```yaml
path: |
  apps/api/**/*.log
  apps/worker/**/*.log
```

## Inputs

| Input | Required | Default | CLI flag | Description |
| --- | --- | --- | --- | --- |
| `path` | yes | | `--paths` | Log file or glob, relative to the workspace unless absolute. One path or glob per line. Each line is a separate `--paths` value. |
| `pattern` | no | CLI default | `--pattern` | Regular expression that marks an error line. The default is the same string the CLI uses. |
| `window` | no | `60` | `--window` | Window size in seconds. Timestamped errors are counted in windows of this length aligned to the Unix epoch. |
| `threshold` | no | `10` | `--threshold` | A count at or above this value is a spike. A log with no timestamps is compared with this number as one total. |
| `multiplier` | no | `3` | `--multiplier` | A window is also a spike when its count is at least this multiple of the median of earlier windows. The window under test is left out of its own median. |
| `fail-on-spike` | no | `false` | `--fail-on-spike` | `true` or `false`. When `true`, the step exits 1 if a spike is found, after the summary and outputs are written. |
| `report-path` | no | a file under `$RUNNER_TEMP/log-spike/` | | Where to write the Markdown report. The `report-path` output is the absolute path that was written. |
| `json-path` | no | a file under `$RUNNER_TEMP/log-spike/` | `--json-out` | Where to write the JSON result. |
| `python-version` | no | `3.12` | | Python used to run the scanner. Must be 3.11 or newer. The action runs `actions/setup-python`, which leaves that Python on `PATH` for later steps in the same job. |

The default pattern is `ERROR|CRITICAL|Traceback|FATAL`. An empty `pattern`, `window`, `threshold`, or `multiplier` uses the default. `fail-on-spike` accepts `true` and `false` in any letter case. Any other value fails the step with exit 2 and does not write a report.

## Outputs

| Output | Description |
| --- | --- |
| `spike-count` | Decimal string. Length of the JSON `spikes` array. A log with no timestamps contributes `1` when the total meets the threshold, and `0` otherwise. |
| `report-path` | Absolute path of the Markdown report. The job summary receives the same text. |
| `has-spike` | The string `true` when `spike-count` is greater than zero, otherwise the string `false`. |

The summary names up to 20 scanned files, then says how many more there were. The totals table still counts every file. A glob that matches nothing succeeds with `spike-count` `0`, and the summary says that no files matched.

Exit 2 means the scan did not finish: the path input was empty, the pattern was not a valid regex, a number was rejected, or a file could not be read. That step does not publish outputs or a report.

## Sample job summary

The block below is the job summary from the [Sample log with a spike](https://github.com/dkupratis-debug/log-spike-action/actions/runs/49715933493/job/153147535659) job in [example workflow run 49715933493](https://github.com/dkupratis-debug/log-spike-action/actions/runs/49715933493). That job scanned [`examples/logs/api-spike.log`](examples/logs/api-spike.log) with the defaults: the pattern in the table above, a 60 second window, a threshold of 10, and a multiplier of 3. The log is synthetic sample data, checked in so the workflow can run it. The same text was written to the step log and to `$GITHUB_STEP_SUMMARY`.

```markdown
Scanned `examples/logs/api-spike.log` with pattern `ERROR|CRITICAL|Traceback|FATAL`.

# Log spike report

## Totals

| Metric | Value |
| --- | --- |
| Files scanned | 1 |
| Error lines | 16 |
| Error types | 2 |
| Spike windows | 1 |
| Window | 60s |
| Threshold | 10 |
| Multiplier | 3 |

## Top error types

| Count | Error type |
| ---: | --- |
| 10 | ERROR sample-api request timeout |
| 6 | ERROR sample-api connection reset |

## Spike windows

| Start | End | Count | Baseline median | Reason |
| --- | --- | ---: | ---: | --- |
| 2024-03-01T12:02:00+00:00 | 2024-03-01T12:03:00+00:00 | 12 | 2 | threshold+multiplier |
```

`examples/logs/api-quiet.log` is a second synthetic log. With the same defaults it has error lines and no spike, including when `fail-on-spike` is `true`. The example workflow runs that case on Python 3.11.

## Local CLI

```bash
python -m pip install -e .
python -m log_spike --paths examples/logs/api-spike.log
```

The CLI prints the report that starts at `# Log spike report`. The line that names the scanned file is added by the action, not by the CLI. `--json-out results.json` writes the same result as JSON. The process exits 0 when the scan finishes, including when a spike is found. It exits 1 only when `--fail-on-spike` is set and a spike is found. It exits 2 for a bad pattern, a rejected number, or a file it cannot read.

```bash
python -m log_spike \
  --paths 'logs/**/*.log' \
  --pattern 'ERROR|CRITICAL|Traceback|FATAL' \
  --window 60 \
  --threshold 10 \
  --multiplier 3 \
  --json-out results.json
```

Repeat `--paths` to add another glob.

## Development

Python 3.11 or 3.12:

```bash
python -m pip install -e .
python -m pip install -r requirements-dev.txt
ruff check .
pytest
```

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs `ruff check .` and `pytest` on Python 3.11 and 3.12 for pushes and pull requests. [`.github/workflows/example.yml`](.github/workflows/example.yml) runs the action on the sample logs for the same events. The action entry point covered by the tests is `python -m log_spike.action`.

The example workflow runs on `ubuntu-latest`. The action's run step is bash.

## License

[MIT License](LICENSE). Copyright David Kupratis.
