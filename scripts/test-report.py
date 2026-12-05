#!/usr/bin/env python3
"""Summarize XCTest .xcresult bundles: per-test duration and flake rate.

Reads ``xcrun xcresulttool get test-results`` output, so it works with the
result bundle Xcode writes for a normal run. When tests are run with
``-retry-tests-on-failure``, a test that failed an attempt but ultimately
passed is reported as flaky.

Optionally reads CI step timings from a directory of ``*.timing`` files
(``<start-epoch> <end-epoch>``) and flags tests over a duration budget. A
budget breach is reported, never fatal, so slow tests stay visible without
turning the build red.

``--write-durations`` writes the per-test median durations used by
``scripts/shard-plan.py`` to balance CI shards. Retried tests contribute a
passing attempt's duration, not the sum of the failed and retried runs.

Usage:
    python3 scripts/test-report.py \
        --result 'build/test-results/*.xcresult' \
        --steps build/test-results/steps \
        --budget 60 \
        --output build/test-results \
        --write-durations build/test-results/test-durations.json \
        --github-summary "$GITHUB_STEP_SUMMARY"
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEFAULT_BUDGET_SECONDS = 60.0


def row_sort_key(row: dict) -> tuple[int, float]:
    """Rank failures and flakes above clean passes, then by duration.

    Attention items must stay at the top of the markdown table so ``--slowest``
    cannot hide a fast failure behind a long tail of passing tests.
    """
    if row["result"] != "Passed":
        bucket = 0
    elif row["flaky"]:
        bucket = 1
    else:
        bucket = 2
    return bucket, -row["duration"]


def xcresult_json(subcommand: str, path: Path) -> dict:
    completed = subprocess.run(
        [
            "xcrun", "xcresulttool", "get", "test-results", subcommand,
            "--path", str(path), "--compact",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(completed.stdout)


def test_cases(nodes, suite=None):
    """Yield ``(suite_name, test_case_node)`` pairs from the result tree."""
    for node in nodes:
        node_type = node.get("nodeType")
        children = node.get("children") or []
        if node_type == "Test Suite":
            yield from test_cases(children, node.get("name"))
        elif node_type == "Test Case":
            yield suite or "", node
        else:
            yield from test_cases(children, suite)


def attempt_nodes(case):
    """Collect the per-attempt nodes under a test case.

    Normal runs have no attempt nodes. Retried runs wrap each attempt in a
    ``Repetition`` node; newer result formats may use ``Test Case Run``.
    """
    runs = []
    repetitions = []

    def visit(node):
        for child in node.get("children") or []:
            node_type = child.get("nodeType")
            if node_type == "Test Case Run":
                runs.append(child)
            elif node_type == "Repetition":
                repetitions.append(child)
            visit(child)

    visit(case)
    return runs or repetitions


def summarize_bundle(path: Path):
    summary = xcresult_json("summary", path)
    tests = xcresult_json("tests", path)

    rows = []
    for suite, case in test_cases(tests.get("testNodes") or []):
        runs = attempt_nodes(case)
        attempts = len(runs) or 1
        if runs:
            durations = [
                float(run.get("durationInSeconds") or 0) for run in runs
            ]
            duration = sum(durations)
            passing = [
                attempt
                for attempt, run in zip(durations, runs)
                if run.get("result") == "Passed"
            ]
        else:
            duration = case.get("durationInSeconds") or 0
            passing = []
        result = case.get("result") or "unknown"
        flaky = result == "Passed" and any(
            run.get("result") == "Failed" for run in runs
        )
        # A retried flake must not double the shard-plan baseline: use a
        # passing attempt's duration, not the sum of the failed and retried run.
        if passing:
            baseline_duration = statistics.median(passing)
        elif runs:
            baseline_duration = duration / attempts
        else:
            baseline_duration = duration
        rows.append({
            "test": f"{suite}/{case.get('name')}" if suite else case.get("name", "<unnamed>"),
            "result": result,
            "attempts": attempts,
            "duration": round(duration, 3),
            "baselineDuration": round(baseline_duration, 3),
            "flaky": flaky,
        })

    rows.sort(key=row_sort_key)
    return summary, rows


def read_bundle(path: Path) -> tuple[Path, dict | None, list | None, str | None]:
    """Summarize one bundle, returning the read error instead of raising.

    ``xcresulttool`` runs as an external process, so reading bundles in
    parallel overlaps those invocations. ``pool.map`` preserves the input
    order, which keeps the report stable even though reads finish out of order.
    """
    try:
        summary, rows = summarize_bundle(path)
    except subprocess.CalledProcessError as error:
        return path, None, None, error.stderr or str(error)
    return path, summary, rows, None


def format_duration(seconds: float) -> str:
    minutes, remainder = divmod(int(round(seconds)), 60)
    if minutes:
        return f"{minutes}m {remainder}s"
    return f"{remainder}s"


def load_step_timings(directory: str | None) -> list[dict]:
    """Read ``*.timing`` files written by CI steps (``<start> <end>``)."""
    if not directory:
        return []
    steps = []
    for path in sorted(Path(directory).glob("*.timing")):
        try:
            start, end = (float(part) for part in path.read_text().split())
        except (OSError, ValueError):
            print(f"warning: could not read step timing {path}", file=sys.stderr)
            continue
        if end < start:
            continue
        steps.append({
            "step": path.stem.replace("-", " "),
            "duration": round(end - start, 1),
        })
    steps.sort(key=lambda step: step["duration"], reverse=True)
    return steps


def markdown_for_steps(steps: list[dict]) -> list[str]:
    if not steps:
        return []
    total = sum(step["duration"] for step in steps)
    lines = [
        "### CI step timings",
        "",
        "| Step | Duration |",
        "|---|---:|",
    ]
    for step in steps:
        lines.append(f"| {step['step']} | {format_duration(step['duration'])} |")
    lines.extend([
        f"| **accounted** | **{format_duration(total)}** |",
        "",
    ])
    return lines


def markdown_for(
    bundle: Path, summary: dict, rows: list, slowest: int, budget: float
) -> list[str]:
    total = len(rows)
    flaky = sum(1 for row in rows if row["flaky"])
    flake_rate = (flaky / total * 100) if total else 0.0
    failed = sum(1 for row in rows if row["result"] == "Failed")
    skipped = sum(1 for row in rows if row["result"] == "Skipped")
    duration = sum(row["duration"] for row in rows)
    over_budget = [row for row in rows if budget > 0 and row["duration"] > budget]

    lines = [
        f"### Test summary — `{bundle.name}`",
        "",
        f"Result: **{summary.get('result', 'unknown')}** · "
        f"{summary.get('passedTests', total - failed - skipped)} passed, "
        f"{summary.get('failedTests', failed)} failed, "
        f"{summary.get('skippedTests', skipped)} skipped · "
        f"{format_duration(duration)}",
        "",
        f"Flake rate: **{flake_rate:.1f}%** ({flaky} of {total} tests)",
        "",
    ]
    if budget > 0:
        if over_budget:
            names = ", ".join(
                f"`{row['test']}` ({row['duration']:.1f}s)" for row in over_budget
            )
            lines.append(
                f"Duration budget: **{budget:g}s** · "
                f"**{len(over_budget)} over budget**: {names}"
            )
        else:
            lines.append(
                f"Duration budget: **{budget:g}s** · no tests over budget"
            )
        lines.append("")
    lines.extend([
        "| Test | Result | Attempts | Duration | Flaky |",
        "|---|---|---:|---:|:---:|",
    ])
    attention = [
        row for row in rows if row["result"] != "Passed" or row["flaky"]
    ]
    clean = [
        row for row in rows if row["result"] == "Passed" and not row["flaky"]
    ]
    if slowest > 0:
        visible = attention + clean[: max(0, slowest - len(attention))]
    else:
        visible = rows
    for row in visible:
        marker = " ⚠" if budget > 0 and row["duration"] > budget else ""
        lines.append(
            f"| `{row['test']}` | {row['result']} | {row['attempts']} "
            f"| {row['duration']:.1f}s{marker} | {'yes' if row['flaky'] else ''} |"
        )
    hidden = len(rows) - len(visible)
    if hidden > 0:
        lines.append(f"| _+{hidden} more passing tests_ | | | | |")
    lines.append("")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--result", action="append", required=True,
        help="Path or glob to an .xcresult bundle (repeatable).",
    )
    parser.add_argument(
        "--steps",
        help="Directory of CI step timing files (*.timing) to include in the report.",
    )
    parser.add_argument(
        "--budget", type=float, default=DEFAULT_BUDGET_SECONDS,
        help="Per-test duration budget in seconds; slower tests are flagged, "
             "not failed. 0 disables the check (default: 60).",
    )
    parser.add_argument(
        "--max-flake-rate",
        type=float,
        default=None,
        help="Fail (exit 1) if the overall flake rate percentage exceeds this "
             "value. Reports are still written (default: no limit).",
    )
    parser.add_argument(
        "--output", help="Directory for report.md and report.json.",
    )
    parser.add_argument(
        "--github-summary",
        help="Append the markdown report to this file (usually $GITHUB_STEP_SUMMARY).",
    )
    parser.add_argument(
        "--write-durations",
        type=Path,
        help="Write a per-test duration baseline for scripts/shard-plan.py.",
    )
    parser.add_argument(
        "--slowest", type=int, default=20,
        help="Maximum rows in the markdown table; 0 means all (default: 20).",
    )
    args = parser.parse_args()

    paths = []
    for pattern in args.result:
        matches = sorted(glob.glob(pattern, recursive=True))
        if not matches:
            print(f"warning: no result bundle matches {pattern}", file=sys.stderr)
        paths.extend(Path(match) for match in matches)
    if not paths:
        print("error: no result bundles to summarize", file=sys.stderr)
        return 1

    markdown = ["## UI test report", ""]
    payload = {"bundles": []}
    total_tests = 0
    total_flaky = 0
    over_budget = []
    duration_samples: dict[str, list[float]] = {}

    # Each bundle needs two xcresulttool subprocesses; read a bounded number of
    # bundles at once so 8-12 shards finish in roughly the slowest bundle's time
    # instead of the sum. map() preserves order, so the report is unchanged.
    max_workers = min(8, len(paths))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = list(pool.map(read_bundle, paths))

    for path, summary, rows, read_error in results:
        if read_error is not None:
            print(f"warning: could not read {path}: {read_error}", file=sys.stderr)
            continue
        total_tests += len(rows)
        total_flaky += sum(1 for row in rows if row["flaky"])
        for row in rows:
            name = re.sub(r"\(\)$", "", row["test"])
            duration_samples.setdefault(name, []).append(
                row["baselineDuration"]
            )
        if args.budget > 0:
            over_budget.extend(
                {
                    "test": row["test"],
                    "duration": row["duration"],
                    "bundle": path.name,
                }
                for row in rows
                if row["duration"] > args.budget
            )
        markdown.extend(markdown_for(path, summary, rows, args.slowest, args.budget))
        payload["bundles"].append({
            "path": str(path),
            "result": summary.get("result"),
            "duration": round(
                (summary.get("finishTime") or 0) - (summary.get("startTime") or 0), 3
            ),
            "tests": rows,
        })

    if not payload["bundles"]:
        print("error: no readable result bundles", file=sys.stderr)
        return 1

    flake_rate = (total_flaky / total_tests * 100) if total_tests else 0.0
    steps = load_step_timings(args.steps)
    payload["totalTests"] = total_tests
    payload["flakyTests"] = total_flaky
    payload["flakeRate"] = round(flake_rate, 2)
    payload["budgetSeconds"] = args.budget
    payload["overBudget"] = over_budget
    payload["steps"] = steps

    markdown.extend(markdown_for_steps(steps))
    markdown.extend([
        f"**Overall flake rate: {flake_rate:.1f}% ({total_flaky} of {total_tests} tests)**",
        "",
        "_A flaky test failed at least one attempt but ultimately passed. "
        "Runs without `-retry-tests-on-failure` cannot report flakes._",
        "",
    ])
    report = "\n".join(markdown)
    print(report)

    if args.output:
        output = Path(args.output)
        output.mkdir(parents=True, exist_ok=True)
        (output / "report.md").write_text(report)
        (output / "report.json").write_text(json.dumps(payload, indent=2) + "\n")
        print(f"wrote {output / 'report.md'} and {output / 'report.json'}", file=sys.stderr)

    if args.write_durations:
        durations = {
            name: round(statistics.median(samples), 3)
            for name, samples in sorted(duration_samples.items())
            if samples
        }
        args.write_durations.parent.mkdir(parents=True, exist_ok=True)
        args.write_durations.write_text(
            json.dumps(
                {
                    "source": (
                        "scripts/test-report.py (median across bundles of "
                        "passing attempts)"
                    ),
                    "durations": durations,
                },
                indent=2,
            )
            + "\n"
        )
        print(f"wrote {args.write_durations}", file=sys.stderr)

    if args.github_summary:
        with open(args.github_summary, "a") as summary_file:
            summary_file.write(report + "\n")

    if args.max_flake_rate is not None and flake_rate > args.max_flake_rate:
        print(
            f"error: flake rate {flake_rate:.1f}% exceeds "
            f"--max-flake-rate {args.max_flake_rate:g}%",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
