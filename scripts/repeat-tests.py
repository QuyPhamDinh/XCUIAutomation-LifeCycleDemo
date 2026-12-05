#!/usr/bin/env python3
"""Run UI tests repeatedly and report per-test stability and typing paths.

A single green run is not evidence that a faster typing strategy is reliable.
This script runs the same plan several times, keeps a result bundle and log per
iteration, and summarizes pass rates plus how each typed field was verified.

Usage:
    python3 scripts/repeat-tests.py --plan Smoke --iterations 5
    python3 scripts/repeat-tests.py --only-testing LoginTests --iterations 5
    python3 scripts/repeat-tests.py --build --plan All --iterations 3
    python3 scripts/repeat-tests.py --project Other.xcodeproj \
        --scheme Other --target OtherUITests --plan Smoke

The project, scheme, and UI test target default to this repository so the
existing Makefile target keeps working, and can be overridden for another
Xcode project.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROJECT = "WDIODemoAutomation.xcodeproj"
DEFAULT_SCHEME = "WDIODemoAutomation"
DEFAULT_TARGET = "WDIODemoAutomationUITests"

TEST_CASE = re.compile(
    r"Test Case '-\[([\w.]+) (\w+)\]' (passed|failed) "
    r"\(([\d.]+) seconds\)"
)
TYPING = re.compile(
    r"\[typing\] (whole|suffix-repair|paced-fallback|failed) "
    r"field=(\S+) chars=(\d+) elapsed=([\d.]+)s"
)
TYPING_MODES = ("whole", "suffix-repair", "paced-fallback", "failed")


def available_plans(project: Path) -> dict[str, Path]:
    """Discover test plans next to the Xcode project."""
    return {path.stem: path for path in sorted(project.parent.glob("*.xctestplan"))}


def filters_for_plan(
    plan_path: Path, target: str = DEFAULT_TARGET
) -> tuple[list[str], list[str]]:
    """Read this target's ``selectedTests`` and ``skippedTests`` from a plan.

    Plans without ``selectedTests`` (such as ``All.xctestplan``) return empty
    lists and therefore run the whole suite.
    """
    try:
        payload = json.loads(plan_path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(
            f"error: could not read test plan {plan_path.name}: {error}"
        ) from error
    selected: list[str] = []
    skipped: list[str] = []
    for entry in payload.get("testTargets") or []:
        target_name = (entry.get("target") or {}).get("name")
        if target_name and target_name != target:
            continue
        selected.extend(
            test
            for test in (entry.get("selectedTests") or [])
            if isinstance(test, str) and test
        )
        skipped.extend(
            test
            for test in (entry.get("skippedTests") or [])
            if isinstance(test, str) and test
        )
    return selected, skipped


def run(cmd: list[str], *, timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=timeout,
    )


def destination_from_pin() -> str:
    pin_path = ROOT / "ci/simulator.json"
    if pin_path.exists():
        pin = json.loads(pin_path.read_text())
        runtime = pin.get("runtime", "").removeprefix("iOS ")
        if pin.get("device") and runtime:
            return f"platform=iOS Simulator,name={pin['device']},OS={runtime}"
    return ""


def booted_destination() -> str:
    try:
        output = run(["xcrun", "simctl", "list", "devices", "booted", "-j"], timeout=120)
        devices = json.loads(output.stdout)["devices"]
        udids = [entry["udid"] for entries in devices.values() for entry in entries]
    except (subprocess.SubprocessError, json.JSONDecodeError):
        return ""
    return f"platform=iOS Simulator,id={udids[0]}" if udids else ""


def resolve_destination(explicit: str) -> str:
    destination = explicit or booted_destination() or destination_from_pin()
    if not destination:
        raise SystemExit(
            "error: no destination; boot a simulator or pass --destination"
        )
    return destination


def destination_udid(destination: str) -> str | None:
    marker = "id="
    if marker not in destination:
        return None
    return destination.split(marker, 1)[1].split(",")[0].strip()


def reset_simulator(udid: str) -> None:
    """Reboot between runs so a wedged HID/keyboard service cannot leak over."""
    print(f"resetting simulator {udid}...", flush=True)
    try:
        subprocess.run(
            ["xcrun", "simctl", "shutdown", udid],
            text=True,
            capture_output=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        print("warning: simulator shutdown timed out", flush=True)

    try:
        boot = subprocess.run(
            ["xcrun", "simctl", "boot", udid],
            text=True,
            capture_output=True,
            timeout=180,
        )
        if boot.returncode != 0 and "Booted" not in boot.stderr:
            print(f"warning: simulator boot: {boot.stderr.strip()}", flush=True)
        subprocess.run(
            ["xcrun", "simctl", "bootstatus", udid, "-b"],
            text=True,
            capture_output=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        print("warning: simulator boot timed out", flush=True)


def derived_data(project: Path) -> Path:
    """Build output directory, next to the project like the default setup."""
    return project.parent / "build/DerivedData"


def display_path(path: Path) -> str:
    """Show repo-relative paths when possible, absolute paths otherwise."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def find_xctestrun(explicit: str | None, project: Path) -> Path | None:
    if explicit:
        path = Path(explicit)
        return path if path.is_absolute() else ROOT / path
    return next(iter(derived_data(project).glob("Build/Products/*.xctestrun")), None)


def build_for_testing(destination: str, project: Path, scheme: str) -> Path:
    print(f"Building for testing (destination: {destination})", flush=True)
    started = time.monotonic()
    result = run(
        [
            "xcodebuild",
            "build-for-testing",
            "-project",
            str(project),
            "-scheme",
            scheme,
            "-testPlan",
            "All",
            "-destination",
            destination,
            "-derivedDataPath",
            str(derived_data(project)),
        ],
        timeout=None,
    )
    if result.returncode != 0:
        print(result.stdout[-8000:], file=sys.stderr)
        print(result.stderr[-8000:], file=sys.stderr)
        raise SystemExit("error: build-for-testing failed")
    print(f"Built in {time.monotonic() - started:.1f}s", flush=True)

    built = find_xctestrun(None, project)
    if built is None:
        raise SystemExit("error: build-for-testing produced no .xctestrun")
    return built


def normalize_filters(
    filters: list[str],
    target: str = DEFAULT_TARGET,
    flag: str = "-only-testing",
) -> list[str]:
    normalized = []
    for raw in filters:
        # Xcode's plan editor writes `Class/method()`; -only-testing expects
        # `Class/method` for both selected and skipped entries.
        value = re.sub(r"\(\)$", "", raw.strip()).strip()
        if not value:
            continue
        if "/" in value and not value.startswith(f"{target}/"):
            value = f"{target}/{value}"
        elif "/" not in value:
            value = f"{target}/{value}"
        normalized.append(f"{flag}:{value}")
    return normalized


def run_iteration(
    iteration: int,
    iterations: int,
    xctestrun: Path,
    destination: str,
    only: list[str],
    result_root: Path,
    timeout: float,
) -> dict:
    result_path = result_root / f"run-{iteration:02d}.xcresult"
    log_path = result_root / f"run-{iteration:02d}.log"
    cmd = [
        "xcodebuild",
        "test-without-building",
        "-xctestrun",
        str(xctestrun),
        "-destination",
        destination,
        "-parallel-testing-enabled",
        "NO",
        "-resultBundlePath",
        str(result_path),
        *only,
    ]

    print(f"[{iteration}/{iterations}] running...", flush=True)
    started = time.monotonic()
    timed_out = False
    try:
        completed = run(cmd, timeout=timeout)
        output = completed.stdout + "\n" + completed.stderr
        returncode = completed.returncode
    except subprocess.TimeoutExpired as error:
        timed_out = True
        returncode = -1
        output = (error.stdout or "") + "\n" + (error.stderr or "")
        if isinstance(output, bytes):
            output = output.decode(errors="replace")
    elapsed = time.monotonic() - started
    log_path.write_text(output)

    tests: dict[str, dict] = {}
    for match in TEST_CASE.finditer(output):
        test_class, method, status, duration = (
            match.group(1).split(".")[-1],
            match.group(2),
            match.group(3),
            float(match.group(4)),
        )
        tests[f"{test_class}/{method}"] = {
            "status": status,
            "duration": duration,
        }

    typing = {mode: 0 for mode in TYPING_MODES}
    for match in TYPING.finditer(output):
        typing[match.group(1)] += 1

    failed = returncode != 0 or any(test["status"] != "passed" for test in tests.values())
    marker = "PASS" if not failed else ("TIMEOUT" if timed_out else "FAIL")
    typed = ""
    if any(typing.values()):
        typed = " typing: " + ", ".join(
            f"{mode}={typing[mode]}" for mode in TYPING_MODES if typing[mode]
        )
    print(f"[{iteration}/{iterations}] {marker} in {elapsed:.1f}s{typed}", flush=True)
    if failed:
        print(f"  log: {log_path.relative_to(ROOT)}", flush=True)
        for test, details in tests.items():
            if details["status"] != "passed":
                print(f"  {test}: {details['status']}", flush=True)

    return {
        "iteration": iteration,
        "passed": not failed,
        "timedOut": timed_out,
        "returncode": returncode,
        "wallSeconds": round(elapsed, 2),
        "tests": tests,
        "typing": typing,
        "result": str(result_path.relative_to(ROOT)),
        "log": str(log_path.relative_to(ROOT)),
    }


def summarize(runs: list[dict], filters: list[str]) -> dict:
    names = sorted({name for run in runs for name in run["tests"]})
    per_test = {}
    for name in names:
        durations = [
            run["tests"][name]["duration"]
            for run in runs
            if name in run["tests"]
        ]
        passed = sum(
            1
            for run in runs
            if run["tests"].get(name, {}).get("status") == "passed"
        )
        per_test[name] = {
            "runs": len(durations),
            "passed": passed,
            "failed": len(durations) - passed,
            "missing": len(runs) - len(durations),
            "medianSeconds": round(statistics.median(durations), 2) if durations else None,
            "minSeconds": round(min(durations), 2) if durations else None,
            "maxSeconds": round(max(durations), 2) if durations else None,
        }

    typing = {
        mode: sum(run["typing"][mode] for run in runs) for mode in TYPING_MODES
    }
    return {
        "startedAt": datetime.now(timezone.utc).isoformat(),
        "filters": filters,
        "runs": runs,
        "tests": per_test,
        "typing": typing,
    }


def print_summary(summary: dict) -> None:
    print("\nPer-test results")
    print(f"{'test':<48} {'runs':>4} {'pass':>4} {'fail':>4} {'median':>8}")
    for name, details in summary["tests"].items():
        median = (
            f"{details['medianSeconds']:.1f}s"
            if details["medianSeconds"] is not None
            else "-"
        )
        print(
            f"{name:<48} {details['runs']:>4} {details['passed']:>4} "
            f"{details['failed']:>4} {median:>8}"
        )

    typing = summary["typing"]
    print(
        "\nTyping: "
        + ", ".join(f"{mode}={typing[mode]}" for mode in TYPING_MODES)
    )
    if typing["failed"]:
        print("Typing failures are reported in the per-run logs.")
    if typing["whole"] == 0 and typing["paced-fallback"] == 0:
        print("note: no [typing] markers found; check that test stdout is in the log.")

    total = sum(details["runs"] for details in summary["tests"].values())
    passed = sum(details["passed"] for details in summary["tests"].values())
    failed_runs = sum(1 for run in summary["runs"] if not run["passed"])
    print(f"\nResult: {passed}/{total} test executions passed, {failed_runs} failed run(s)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", default="All", help="Test plan to run (default: All).")
    parser.add_argument(
        "--project",
        default=DEFAULT_PROJECT,
        help=f"Xcode project (default: {DEFAULT_PROJECT}).",
    )
    parser.add_argument(
        "--scheme",
        default=DEFAULT_SCHEME,
        help=f"Xcode scheme (default: {DEFAULT_SCHEME}).",
    )
    parser.add_argument(
        "--target",
        default=DEFAULT_TARGET,
        help=f"UI test target used for -only-testing and plan filters "
             f"(default: {DEFAULT_TARGET}).",
    )
    parser.add_argument(
        "--iterations", type=int, default=5, help="Number of runs (default: 5)."
    )
    parser.add_argument(
        "--only-testing",
        action="append",
        default=[],
        help="Limit to a class or class/method; repeatable.",
    )
    parser.add_argument("--destination", default="", help="xcodebuild destination.")
    parser.add_argument("--xctestrun", default=None, help="Explicit .xctestrun path.")
    parser.add_argument(
        "--build",
        action="store_true",
        help="Build for testing before running (also builds when no xctestrun exists).",
    )
    parser.add_argument(
        "--timeout", type=float, default=900, help="Per-iteration timeout in seconds."
    )
    parser.add_argument(
        "--reset-simulator",
        action="store_true",
        help="Reboot the simulator before each run (use for stability studies).",
    )
    parser.add_argument(
        "--result-dir",
        default=None,
        help="Where to write result bundles and logs "
             "(default: <project dir>/build/repeat).",
    )
    args = parser.parse_args()

    if args.iterations < 1:
        raise SystemExit("error: --iterations must be at least 1")

    project = Path(args.project)
    if not project.is_absolute():
        project = ROOT / project
    if not project.exists():
        raise SystemExit(f"error: Xcode project not found: {project}")

    plans = available_plans(project)
    if args.plan not in plans:
        raise SystemExit(
            f"error: unknown plan {args.plan!r} "
            f"(choose from {', '.join(plans)})"
        )
    plan_selected, plan_skipped = filters_for_plan(plans[args.plan], args.target)

    destination = resolve_destination(args.destination)

    xctestrun = find_xctestrun(args.xctestrun, project)
    if args.build or xctestrun is None:
        xctestrun = build_for_testing(destination, project, args.scheme)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if args.result_dir:
        result_dir = Path(args.result_dir)
        if not result_dir.is_absolute():
            result_dir = ROOT / result_dir
    else:
        result_dir = project.parent / "build/repeat"
    result_root = result_dir / f"{args.plan}-{stamp}"
    result_root.mkdir(parents=True, exist_ok=True)

    only = [
        *normalize_filters(
            [*plan_selected, *args.only_testing], args.target, "-only-testing"
        ),
        *normalize_filters(plan_skipped, args.target, "-skip-testing"),
    ]
    print(f"Plan: {args.plan}")
    print(f"Project: {project}")
    print(f"Scheme: {args.scheme}")
    print(f"Target: {args.target}")
    print(f"Destination: {destination}")
    print(f"xctestrun: {xctestrun}")
    print(f"Runs: {args.iterations}")
    if only:
        print(f"Filter: {' '.join(only)}")
    print(f"Results: {display_path(result_root)}\n")
    sys.stdout.flush()

    udid = destination_udid(destination)
    if args.reset_simulator and udid is None:
        print("note: --reset-simulator needs a destination with an id=", flush=True)

    runs = []
    for iteration in range(1, args.iterations + 1):
        if args.reset_simulator and udid:
            reset_simulator(udid)
        runs.append(
            run_iteration(
                iteration,
                args.iterations,
                xctestrun,
                destination,
                only,
                result_root,
                args.timeout,
            )
        )

    summary = summarize(runs, only)
    summary["plan"] = args.plan
    summary["destination"] = destination
    summary["iterations"] = args.iterations
    summary_path = result_root / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")

    print_summary(summary)
    print(f"\nSummary: {summary_path.relative_to(ROOT)}")
    return 0 if all(run["passed"] for run in runs) else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.TimeoutExpired as error:
        print(f"error: timed out: {error.cmd}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
