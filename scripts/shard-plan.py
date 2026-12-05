#!/usr/bin/env python3
"""Discover UI test classes and plan balanced, parallel-safe shards.

The workflow should not name test classes in YAML: a new ``*Tests.swift`` file
must join the matrix on its own. This script scans the test sources, extracts
every class and ``test*`` method, and bin-packs the classes into a small number
of shards using the duration baseline from a previous ``report.json``.

Two details keep the plan safe:

* Tests that drive SpringBoard (the App Switcher test) cannot share a simulator
  with another worker, so those methods are pulled out of their class and put in
  one serial shard. A ``// @serial`` or ``// serial:`` directive covers tests
  that reach system UI through a renamed helper. Everything else may use
  Xcode's clone-based workers.
* Missing durations fall back to an even split, so the first run or a brand new
  class still produces a valid plan. A class larger than the target shard time
  is split into method-level units so it cannot pin a shard by itself.
* Comments and string literals are masked before brace matching, so commented
  stubs and text such as ``"{"`` cannot silently drop a class from the plan.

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
# helper it calls, so detection stays automatic as classes move around. An
# explicit ``// @serial`` or ``// serial:`` directive (in the method body or the
# comment block above it) covers renamed helpers and other system UI.
SERIAL_MARKERS = ("appswitcher", "springboard")
SERIAL_DIRECTIVE_RE = re.compile(r"@serial\b|serial:", re.IGNORECASE)

# Scan the comment- and string-masked source so commented-out stubs and braces
# inside literals cannot change the plan. Superclass is optional so inheritance
# can be resolved across files after every declaration is known.
CLASS_RE = re.compile(
    r"\bclass\s+([A-Za-z_]\w*)"
    r"\s*(?:<[^{}]*?>)?"
    r"\s*(?::\s*([A-Za-z_][\w.]*))?"
)
FUNC_RE = re.compile(r"\bfunc\s+(test[A-Za-z0-9_]+)\s*(?:<[^{}]*?>)?\s*\(")


@dataclass
class TestMethod:
    name: str
    body: str
    leading: str = ""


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
class ClassDeclaration:
    name: str
    superclass: str | None
    path: Path
    raw_body: str
    scrubbed_body: str


@dataclass
class Unit:
    """One packing unit: a whole class, or the non-serial part of a class."""

    class_name: str
    targets: list[str]
    weight: float
    test_count: int


def blank_out(characters: list[str], text: str, start: int, end: int) -> None:
    """Replace ``text[start:end]`` with spaces, preserving newlines and offsets."""
    for index in range(start, min(end, len(text))):
        if text[index] != "\n":
            characters[index] = " "


def string_end(text: str, start: int, hashes: int, multiline: bool) -> int:
    """Return the index just past the closing delimiter of a Swift string."""
    closing = ('"""' if multiline else '"') + "#" * hashes
    index = start
    while True:
        found = text.find(closing, index)
        if found < 0:
            return len(text)
        if hashes == 0 and not multiline:
            # An odd number of backslashes escapes the closing quote.
            backslashes = 0
            probe = found - 1
            while probe >= start and text[probe] == "\\":
                backslashes += 1
                probe -= 1
            if backslashes % 2 == 1:
                index = found + 1
                continue
        return found + len(closing)


def scrub_swift(text: str) -> str:
    """Mask comments and string literals without shifting source offsets.

    Brace matching and the class/function regexes run on the masked text, so a
    commented-out stub or a ``"{"`` inside a literal cannot desynchronise the
    parser. The original text is still used for serial directives, which live in
    comments.
    """
    characters = list(text)
    index = 0
    length = len(text)
    while index < length:
        if text.startswith("//", index):
            end = text.find("\n", index)
            end = length if end < 0 else end
            blank_out(characters, text, index, end)
            index = end
            continue
        if text.startswith("/*", index):
            depth = 1
            end = index + 2
            while end < length and depth:
                if text.startswith("/*", end):
                    depth += 1
                    end += 2
                elif text.startswith("*/", end):
                    depth -= 1
                    end += 2
                else:
                    end += 1
            blank_out(characters, text, index, end)
            index = end
            continue

        hashes = 0
        probe = index
        while probe < length and text[probe] == "#":
            hashes += 1
            probe += 1
        if probe < length and text[probe] == '"':
            multiline = text.startswith('"""', probe)
            content_start = probe + (3 if multiline else 1)
            end = string_end(text, content_start, hashes, multiline)
            blank_out(characters, text, index, end)
            index = end
            continue
        index += 1
    return "".join(characters)


def comment_text(text: str) -> str:
    """Return only the comments in ``text``; string literals are skipped."""
    comments = []
    index = 0
    length = len(text)
    while index < length:
        if text.startswith("//", index):
            end = text.find("\n", index)
            end = length if end < 0 else end
            comments.append(text[index:end])
            index = end
            continue
        if text.startswith("/*", index):
            depth = 1
            end = index + 2
            while end < length and depth:
                if text.startswith("/*", end):
                    depth += 1
                    end += 2
                elif text.startswith("*/", end):
                    depth -= 1
                    end += 2
                else:
                    end += 1
            comments.append(text[index:end])
            index = end
            continue

        hashes = 0
        probe = index
        while probe < length and text[probe] == "#":
            hashes += 1
            probe += 1
        if probe < length and text[probe] == '"':
            multiline = text.startswith('"""', probe)
            content_start = probe + (3 if multiline else 1)
            index = string_end(text, content_start, hashes, multiline)
            continue
        index += 1
    return "\n".join(comments)


def matching_brace(text: str, open_index: int) -> int:
    """Return the index of the brace matching ``text[open_index]``.

    Callers pass comment- and string-masked source, so braces in literals are
    already spaces.
    """
    depth = 0
    for index in range(open_index, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    return len(text) - 1


def leading_comments(text: str, func_start: int) -> str:
    """Return the contiguous comment block immediately above a declaration."""
    lines = text[:func_start].splitlines()
    collected = []
    in_block = False
    for line in reversed(lines):
        stripped = line.strip()
        if in_block:
            collected.append(stripped)
            if "/*" in stripped:
                in_block = False
            continue
        if stripped.endswith("*/"):
            collected.append(stripped)
            # A single-line /* ... */ must not open block mode; only a closing
            # marker without its opener means the block continues upward.
            if "/*" not in stripped:
                in_block = True
            continue
        if not stripped or stripped.startswith(("//", "/*", "*", "@")):
            collected.append(stripped)
            continue
        break
    return "\n".join(reversed(collected))


def parse_declarations(path: Path) -> list[ClassDeclaration]:
    """Read every class declaration in a file, with comments/strings masked."""
    text = path.read_text()
    scrubbed = scrub_swift(text)
    declarations: list[ClassDeclaration] = []
    for class_match in CLASS_RE.finditer(scrubbed):
        superclass = class_match.group(2)
        body_start = scrubbed.find("{", class_match.end())
        if body_start < 0:
            continue
        body_end = matching_brace(scrubbed, body_start)
        declarations.append(
            ClassDeclaration(
                name=class_match.group(1),
                superclass=superclass.split(".")[-1] if superclass else None,
                path=path,
                raw_body=text[body_start + 1 : body_end],
                scrubbed_body=scrubbed[body_start + 1 : body_end],
            )
        )
    return declarations


def methods_for(declaration: ClassDeclaration) -> list[TestMethod]:
    methods = []
    for func_match in FUNC_RE.finditer(declaration.scrubbed_body):
        method_start = declaration.scrubbed_body.find("{", func_match.end())
        if method_start < 0:
            continue
        method_end = matching_brace(declaration.scrubbed_body, method_start)
        methods.append(
            TestMethod(
                name=func_match.group(1),
                body=declaration.raw_body[method_start + 1 : method_end],
                leading=leading_comments(
                    declaration.raw_body, func_match.start()
                ),
            )
        )
    return methods


def inherits_xctest(
    declaration: ClassDeclaration,
    by_name: dict[str, ClassDeclaration],
    seen: frozenset[str] = frozenset(),
) -> bool:
    """True when a class is an XCTest class, directly or through a base class."""
    superclass = declaration.superclass
    if not superclass:
        return False
    if superclass.endswith("TestCase") or superclass.endswith("Tests"):
        return True
    if superclass in seen:
        return False
    parent = by_name.get(superclass)
    if parent is None:
        return False
    return inherits_xctest(parent, by_name, seen | {declaration.name})


def discover(tests_dir: Path) -> list[TestClass]:
    declarations: list[ClassDeclaration] = []
    for path in sorted(tests_dir.rglob("*.swift")):
        declarations.extend(parse_declarations(path))

    by_name: dict[str, ClassDeclaration] = {}
    for declaration in declarations:
        by_name.setdefault(declaration.name, declaration)

    classes: list[TestClass] = []
    seen: dict[str, Path] = {}
    for declaration in declarations:
        if not inherits_xctest(declaration, by_name):
            continue
        methods = methods_for(declaration)
        if not methods:
            continue
        if declaration.name in seen:
            raise SystemExit(
                "error: duplicate test class "
                f"{declaration.name} in {seen[declaration.name]} and "
                f"{declaration.path}"
            )
        seen[declaration.name] = declaration.path
        classes.append(
            TestClass(
                name=declaration.name,
                path=declaration.path,
                methods=methods,
            )
        )
    if not classes:
        raise SystemExit(f"error: no test classes found under {tests_dir}")
    return sorted(classes, key=lambda test_class: test_class.name)


def is_serial(method: TestMethod) -> bool:
    text = f"{method.name} {method.body}".lower()
    if any(marker in text for marker in SERIAL_MARKERS):
        return True
    # ``@serial`` works in a body comment or the comment block above the
    # method, including a bare line inside ``/* ... */``.
    comments = f"{method.leading}\n{comment_text(method.body)}"
    return bool(SERIAL_DIRECTIVE_RE.search(comments))


def normalize_test_name(name: str) -> str:
    return re.sub(r"\(\)$", "", name.strip())


def load_durations(path: Path | None) -> dict[str, float]:
    """Read durations from a baseline file or a raw ``report.json``.

    Both shapes are accepted: ``{"durations": {"Class/test": 12.3}}`` and the
    report payload written by ``scripts/test-report.py``. A per-test
    ``baselineDuration`` (passing attempt) wins over the summed ``duration``
    when present, and the median across bundles keeps one slow run from
    distorting the plan.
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
                value = test.get("baselineDuration")
                if value is None:
                    value = test.get("duration")
                try:
                    duration = float(value)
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
    target_seconds: float = 0.0,
) -> tuple[list[Unit], list[dict], list[str]]:
    units: list[Unit] = []
    serial: list[dict] = []
    split_classes: list[str] = []
    for test_class in classes:
        regular = test_class.regular_methods
        if regular:
            weight = sum(
                method_duration(durations, test_class, method) for method in regular
            )
            # A single huge class would otherwise pin a whole shard. Once it
            # exceeds the target, make each method its own packing unit so the
            # class can span shards without naming classes in YAML.
            split = (
                target_seconds > 0
                and len(regular) > 1
                and weight > target_seconds
            )
            if split:
                split_classes.append(test_class.name)
                for method in regular:
                    units.append(
                        Unit(
                            class_name=test_class.name,
                            targets=[
                                f"{bundle}/{test_class.name}/{method.name}"
                            ],
                            weight=round(
                                method_duration(
                                    durations, test_class, method
                                ),
                                3,
                            ),
                            test_count=1,
                        )
                    )
            else:
                # A class with a serial method cannot be selected by class name:
                # that would pull the SpringBoard test into the parallel shard.
                if test_class.serial_methods:
                    targets = [
                        f"{bundle}/{test_class.name}/{method.name}"
                        for method in regular
                    ]
                else:
                    targets = [f"{bundle}/{test_class.name}"]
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
    return units, serial, split_classes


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
    units, serial, split_classes = build_units(
        classes, bundle, durations, target_minutes * 60
    )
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
                "classes": list(dict.fromkeys(unit.class_name for unit in packed)),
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
        "splitClasses": split_classes,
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
    split = (
        f", split {', '.join(plan['splitClasses'])}"
        if plan["splitClasses"]
        else ""
    )
    lines = [
        f"{len(plan['classes'])} classes, {plan['shardCount']} shards "
        f"({plan['parallelShardCount']} parallel), "
        f"{plan['totalWeight']:.1f}s planned test time{split}"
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
