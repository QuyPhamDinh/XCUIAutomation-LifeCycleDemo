#!/usr/bin/env python3
"""Discover UI test classes and plan balanced, parallel-safe shards.

The workflow should not name test classes in YAML: a new ``*Tests.swift`` file
must join the matrix on its own. This script scans the test sources, extracts
every class and ``test*`` method, and bin-packs the classes into a small number
of shards using the duration baseline from a previous ``report.json``.

Two details keep the plan safe:

* Tests that drive SpringBoard (the App Switcher test) cannot share a simulator
  with another worker, so those methods are pulled out of their class and put in
  one serial shard. Everything else may use Xcode's clone-based workers.
* Missing durations fall back to an even split, so the first run or a brand new
  class still produces a valid plan.

Usage:
    python3 scripts/shard-plan.py \
        --tests-dir WDIODemoAutomationUITests/Tests \
        --bundle WDIODemoAutomationUITests \
        --durations ci/test-durations.json \
        --output build/test-results/shard-plan.json \
        --classes-output build/test-results/test-classes.json \
        --github-output "$GITHUB_OUTPUT"
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_TEST_SECONDS = 60.0
# Cloning a simulator costs about a minute and stresses the 3-core CI runner.
# A two-test shard can spend that time and still hit service-hub failures, so
# only shards with enough work use Xcode's clone-based workers.
DEFAULT_MIN_PARALLEL_TESTS = 4
# A test that touches SpringBoard owns the device UI. Its method body names the
# helper it calls, so detection stays automatic as classes move around.
SERIAL_MARKERS = ("appswitcher", "springboard")

CLASS_RE = re.compile(r"\bclass\s+([A-Za-z_]\w*)\s*:\s*([A-Za-z_][\w.]*)")
FUNC_RE = re.compile(r"\bfunc\s+(test[A-Za-z0-9_]+)\s*\(")


@dataclass
class TestMethod:
    name: str
    body: str


@dataclass
class TestClass:
    name: str
    path: Path
    methods: list[TestMethod] = field(default_factory=list)

    @property
    def serial_methods(self) -> list[TestMethod]:
        return [method for method in self.methods if is_serial(method)]

    @property
    def regular_methods(self) -> list[TestMethod]:
        return [method for method in self.methods if not is_serial(method)]


@dataclass
class Unit:
    """One packing unit: a whole class, or the non-serial part of a class."""

    class_name: str
    targets: list[str]
    weight: float
    test_count: int


def matching_brace(text: str, open_index: int) -> int:
    """Return the index of the brace matching ``text[open_index]``.

    Swift string literals can contain braces, so their contents are skipped.
    Interpolation is rare in these tests and does not contain unbalanced braces.
    """
    depth = 0
    index = open_index
    quote: str | None = None
    while index < len(text):
        character = text[index]
        if quote:
            if character == "\\":
                index += 2
                continue
            if character == quote:
                quote = None
        elif character == '"':
            quote = character
        elif character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return len(text) - 1


def parse_file(path: Path) -> list[TestClass]:
    text = path.read_text()
    classes: list[TestClass] = []
    for class_match in CLASS_RE.finditer(text):
        superclass = class_match.group(2).split(".")[-1]
        if not (superclass.endswith("TestCase") or superclass.endswith("Tests")):
            continue
        body_start = text.find("{", class_match.end())
        if body_start < 0:
            continue
        body_end = matching_brace(text, body_start)
        body = text[body_start + 1 : body_end]
        methods = []
        for func_match in FUNC_RE.finditer(body):
            method_start = body.find("{", func_match.end())
            if method_start < 0:
                continue
            method_end = matching_brace(body, method_start)
            methods.append(
                TestMethod(
                    name=func_match.group(1),
                    body=body[method_start + 1 : method_end],
                )
            )
        if methods:
            classes.append(
                TestClass(name=class_match.group(1), path=path, methods=methods)
            )
    return classes


def discover(tests_dir: Path) -> list[TestClass]:
    classes: list[TestClass] = []
    seen: dict[str, Path] = {}
    for path in sorted(tests_dir.rglob("*.swift")):
        for test_class in parse_file(path):
            if test_class.name in seen:
                raise SystemExit(
                    "error: duplicate test class "
                    f"{test_class.name} in {seen[test_class.name]} and {path}"
                )
            seen[test_class.name] = path
            classes.append(test_class)
    if not classes:
        raise SystemExit(f"error: no test classes found under {tests_dir}")
    return sorted(classes, key=lambda test_class: test_class.name)


def is_serial(method: TestMethod) -> bool:
    text = f"{method.name} {method.body}".lower()
    return any(marker in text for marker in SERIAL_MARKERS)


def normalize_test_name(name: str) -> str:
    return re.sub(r"\(\)$", "", name.strip())


def load_durations(path: Path | None) -> dict[str, float]:
    """Read durations from a baseline file or a raw ``report.json``.

    Both shapes are accepted: ``{"durations": {"Class/test": 12.3}}`` and the
    report payload written by ``scripts/test-report.py``. When the report holds
    several runs, the median duration wins so one slow run does not distort the
    plan.
    """
    if path is None or not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise SystemExit(f"error: invalid duration file {path}: {error}")

    durations: dict[str, float] = {}
    explicit = payload.get("durations")
    if isinstance(explicit, dict):
        for name, value in explicit.items():
            try:
                durations[normalize_test_name(str(name))] = float(value)
            except (TypeError, ValueError):
                continue

    bundles = payload.get("bundles")
    if isinstance(bundles, list):
        samples: dict[str, list[float]] = defaultdict(list)
        for bundle in bundles:
            for test in bundle.get("tests") or []:
                name = normalize_test_name(str(test.get("test") or ""))
                try:
                    duration = float(test.get("duration"))
                except (TypeError, ValueError):
                    continue
                if name:
                    samples[name].append(duration)
        for name, values in samples.items():
            durations[name] = round(statistics.median(values), 3)
    return durations


def method_duration(
    durations: dict[str, float],
    test_class: TestClass,
    method: TestMethod,
) -> float:
    specific = durations.get(f"{test_class.name}/{method.name}")
    if specific is not None:
        return specific
    class_total = durations.get(test_class.name)
    if class_total is not None and test_class.methods:
        return class_total / len(test_class.methods)
    return DEFAULT_TEST_SECONDS


def build_units(
    classes: list[TestClass],
    bundle: str,
    durations: dict[str, float],
) -> tuple[list[Unit], list[dict]]:
    units: list[Unit] = []
    serial: list[dict] = []
    for test_class in classes:
        regular = test_class.regular_methods
        if regular:
            # A class with a serial method cannot be selected by class name: that
            # would pull the SpringBoard test into the parallel shard too.
            if test_class.serial_methods:
                targets = [
                    f"{bundle}/{test_class.name}/{method.name}" for method in regular
                ]
            else:
                targets = [f"{bundle}/{test_class.name}"]
            weight = sum(
                method_duration(durations, test_class, method) for method in regular
            )
            units.append(
                Unit(
                    class_name=test_class.name,
                    targets=targets,
                    weight=round(weight, 3),
                    test_count=len(regular),
                )
            )
        for method in test_class.serial_methods:
            serial.append(
                {
                    "class": test_class.name,
                    "method": method.name,
                    "target": f"{bundle}/{test_class.name}/{method.name}",
                    "weight": round(
                        method_duration(durations, test_class, method), 3
                    ),
                }
            )
    return units, serial


def choose_shard_count(
    units: list[Unit],
    requested: int | None,
    target_minutes: float,
    min_shards: int,
    max_shards: int,
) -> int:
    if not units:
        return 0
    if requested and requested > 0:
        return max(1, min(requested, len(units)))
    total = sum(unit.weight for unit in units)
    if target_minutes > 0:
        count = math.ceil(total / (target_minutes * 60))
    else:
        count = len(units)
    count = max(count, min_shards)
    return max(1, min(count, max_shards, len(units)))


def pack(units: list[Unit], shard_count: int) -> list[list[Unit]]:
    """Longest-processing-time greedy bin packing."""
    shards: list[list[Unit]] = [[] for _ in range(shard_count)]
    loads = [0.0] * shard_count
    for unit in sorted(units, key=lambda item: item.weight, reverse=True):
        index = min(range(shard_count), key=lambda candidate: (loads[candidate], candidate))
        shards[index].append(unit)
        loads[index] += unit.weight
    return [shard for shard in shards if shard]


def build_plan(
    classes: list[TestClass],
    bundle: str,
    durations: dict[str, float],
    requested: int | None,
    target_minutes: float,
    min_shards: int,
    max_shards: int,
    workers: int,
    min_parallel_tests: int = DEFAULT_MIN_PARALLEL_TESTS,
) -> dict:
    units, serial = build_units(classes, bundle, durations)
    shard_count = choose_shard_count(
        units, requested, target_minutes, min_shards, max_shards
    )
    shards = []
    for index, packed in enumerate(pack(units, shard_count), start=1):
        test_count = sum(unit.test_count for unit in packed)
        shard_workers = max(1, min(workers, test_count))
        if test_count < min_parallel_tests:
            shard_workers = 1
        parallel = "YES" if shard_workers > 1 else "NO"
        targets = [target for unit in packed for target in unit.targets]
        shards.append(
            {
                "id": f"shard-{index}",
                "name": f"shard-{index}",
                "label": f"Shard {index}",
                "classes": [unit.class_name for unit in packed],
                "targets": targets,
                "only_testing": " ".join(targets),
                "parallel": parallel,
                "workers": shard_workers,
                "test_count": test_count,
                "weight": round(sum(unit.weight for unit in packed), 3),
            }
        )

    if serial:
        targets = [entry["target"] for entry in serial]
        shards.append(
            {
                "id": "serial",
                "name": "serial",
                "label": "Serial system UI",
                "classes": sorted({entry["class"] for entry in serial}),
                "targets": targets,
                "only_testing": " ".join(targets),
                "parallel": "NO",
                "workers": 1,
                "test_count": len(serial),
                "weight": round(sum(entry["weight"] for entry in serial), 3),
            }
        )

    matrix = {
        "include": [
            {
                "id": shard["id"],
                "name": shard["name"],
                "label": shard["label"],
                "only_testing": shard["only_testing"],
                "parallel": shard["parallel"],
                "workers": shard["workers"],
                "test_count": shard["test_count"],
            }
            for shard in shards
        ]
    }
    return {
        "bundle": bundle,
        "workers": workers,
        "minParallelTests": min_parallel_tests,
        "targetMinutes": target_minutes,
        "requestedShards": requested,
        "shardCount": len(shards),
        "parallelShardCount": sum(1 for shard in shards if shard["parallel"] == "YES"),
        "totalWeight": round(sum(unit.weight for unit in units), 3),
        "classes": [
            {
                "name": test_class.name,
                "path": str(test_class.path),
                "tests": [method.name for method in test_class.methods],
                "serial": [method.name for method in test_class.serial_methods],
            }
            for test_class in classes
        ],
        "durations": durations,
        "shards": shards,
        "matrix": matrix,
    }


def write_github_output(path: Path, plan: dict) -> None:
    matrix = json.dumps(plan["matrix"], separators=(",", ":"))
    with path.open("a") as output:
        output.write("matrix<<SHARD_MATRIX\n")
        output.write(f"{matrix}\n")
        output.write("SHARD_MATRIX\n")
        output.write(f"shard_count={plan['shardCount']}\n")
        output.write(
            "shard_labels="
            + ", ".join(shard["label"] for shard in plan["shards"])
            + "\n"
        )


def summary(plan: dict) -> str:
    lines = [
        f"{len(plan['classes'])} classes, {plan['shardCount']} shards "
        f"({plan['parallelShardCount']} parallel), "
        f"{plan['totalWeight']:.1f}s planned test time"
    ]
    for shard in plan["shards"]:
        mode = (
            f"parallel x{shard['workers']}"
            if shard["parallel"] == "YES"
            else "serial"
        )
        names = ", ".join(shard["classes"]) or "system UI"
        lines.append(
            f"  {shard['label']}: {names} — {shard['test_count']} test(s), "
            f"{shard['weight']:.1f}s, {mode}"
        )
        for target in shard["targets"]:
            lines.append(f"    {target}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tests-dir",
        type=Path,
        default=Path("WDIODemoAutomationUITests/Tests"),
        help="Directory scanned recursively for *Tests.swift classes.",
    )
    parser.add_argument(
        "--bundle",
        default="WDIODemoAutomationUITests",
        help="Test bundle name used in -only-testing targets.",
    )
    parser.add_argument(
        "--durations",
        type=Path,
        help="Baseline JSON or a previous report.json with per-test durations.",
    )
    parser.add_argument(
        "--shards",
        default="auto",
        help="Explicit shard count, or 'auto' to size by duration (default).",
    )
    parser.add_argument(
        "--target-minutes",
        type=float,
        default=5.0,
        help="Auto mode targets this much test time per shard (default: 5).",
    )
    parser.add_argument(
        "--min-shards",
        type=int,
        default=2,
        help="Lower bound for auto mode when enough classes exist (default: 2).",
    )
    parser.add_argument(
        "--max-shards",
        type=int,
        default=4,
        help="Upper bound for auto mode (default: 4).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=2,
        help="Xcode parallel workers per shard (default: 2).",
    )
    parser.add_argument(
        "--min-parallel-tests",
        type=int,
        default=DEFAULT_MIN_PARALLEL_TESTS,
        help="Only shards with at least this many test methods use parallel "
             "workers; smaller shards run serially (default: "
             f"{DEFAULT_MIN_PARALLEL_TESTS}).",
    )
    parser.add_argument("--output", type=Path, help="Write the full plan as JSON.")
    parser.add_argument(
        "--classes-output",
        type=Path,
        help="Write the discovered class/method list as JSON.",
    )
    parser.add_argument(
        "--github-output",
        type=Path,
        help="Append matrix and shard_count to this GitHub output file.",
    )
    args = parser.parse_args()

    requested = None
    if str(args.shards).strip().lower() not in ("", "auto"):
        try:
            requested = int(args.shards)
        except ValueError:
            raise SystemExit(f"error: --shards must be a number or 'auto', got {args.shards!r}")
        if requested < 1:
            raise SystemExit("error: --shards must be at least 1")

    classes = discover(args.tests_dir)
    durations = load_durations(args.durations)
    plan = build_plan(
        classes,
        args.bundle,
        durations,
        requested,
        args.target_minutes,
        max(1, args.min_shards),
        max(1, args.max_shards),
        max(1, args.workers),
        max(1, args.min_parallel_tests),
    )

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(plan, indent=2) + "\n")
    if args.classes_output:
        args.classes_output.parent.mkdir(parents=True, exist_ok=True)
        args.classes_output.write_text(
            json.dumps({"bundle": plan["bundle"], "classes": plan["classes"]}, indent=2)
            + "\n"
        )
    if args.github_output:
        write_github_output(args.github_output, plan)

    print(summary(plan))
    return 0


if __name__ == "__main__":
    sys.exit(main())
