#!/usr/bin/env python3
"""Summarize XCTest .xcresult bundles: per-test duration and flake rate.

Reads ``xcrun xcresulttool get test-results`` output, so it works with the
result bundle Xcode writes for a normal run. When tests are run with
``-retry-tests-on-failure``, a test that failed an attempt but ultimately
passed is reported as flaky.

Usage:
    python3 scripts/test-report.py \
        --result 'build/test-results/*.xcresult' \
        --output build/test-results \
        --github-summary "$GITHUB_STEP_SUMMARY"
"""

from __future__ import annotations

import argparse
import glob
import json
import subprocess
import sys
from pathlib import Path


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
            duration = sum(run.get("durationInSeconds") or 0 for run in runs)
        else:
            duration = case.get("durationInSeconds") or 0
        result = case.get("result") or "unknown"
        flaky = result == "Passed" and any(
            run.get("result") == "Failed" for run in runs
        )
        rows.append({
            "test": f"{suite}/{case.get('name')}" if suite else case.get("name", "<unnamed>"),
            "result": result,
            "attempts": attempts,
            "duration": round(duration, 3),
            "flaky": flaky,
        })

    rows.sort(key=lambda row: row["duration"], reverse=True)
    return summary, rows


def format_duration(seconds: float) -> str:
    minutes, remainder = divmod(int(round(seconds)), 60)
    if minutes:
        return f"{minutes}m {remainder}s"
    return f"{remainder}s"


def markdown_for(bundle: Path, summary: dict, rows: list, slowest: int) -> list[str]:
    total = len(rows)
    flaky = sum(1 for row in rows if row["flaky"])
    flake_rate = (flaky / total * 100) if total else 0.0
    failed = sum(1 for row in rows if row["result"] == "Failed")
    skipped = sum(1 for row in rows if row["result"] == "Skipped")
    duration = sum(row["duration"] for row in rows)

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
        "| Test | Result | Attempts | Duration | Flaky |",
        "|---|---|---:|---:|:---:|",
    ]
    for row in rows[:slowest] if slowest > 0 else rows:
        lines.append(
            f"| `{row['test']}` | {row['result']} | {row['attempts']} "
            f"| {row['duration']:.1f}s | {'yes' if row['flaky'] else ''} |"
        )
    if slowest > 0 and len(rows) > slowest:
        lines.append(f"| _+{len(rows) - slowest} more tests_ | | | | |")
    lines.append("")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--result", action="append", required=True,
        help="Path or glob to an .xcresult bundle (repeatable).",
    )
    parser.add_argument(
        "--output", help="Directory for report.md and report.json.",
    )
    parser.add_argument(
        "--github-summary",
        help="Append the markdown report to this file (usually $GITHUB_STEP_SUMMARY).",
    )
    parser.add_argument(
        "--slowest", type=int, default=20,
        help="Maximum rows in the markdown table; 0 means all (default: 20).",
    )
    args = parser.parse_args()

    paths = []
    for pattern in args.result:
        matches = sorted(glob.glob(pattern))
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

    for path in paths:
        try:
            summary, rows = summarize_bundle(path)
        except subprocess.CalledProcessError as error:
            print(f"warning: could not read {path}: {error.stderr or error}", file=sys.stderr)
            continue
        total_tests += len(rows)
        total_flaky += sum(1 for row in rows if row["flaky"])
        markdown.extend(markdown_for(path, summary, rows, args.slowest))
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
    payload["totalTests"] = total_tests
    payload["flakyTests"] = total_flaky
    payload["flakeRate"] = round(flake_rate, 2)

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

    if args.github_summary:
        with open(args.github_summary, "a") as summary_file:
            summary_file.write(report + "\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
