#!/usr/bin/env python3
"""Select, boot, and provision the iOS simulator used by UI tests.

Pinned runs read ``ci/simulator.json`` so the runtime only changes when a
human updates the pin. ``--latest`` ignores the pin and selects the newest
installed iOS runtime; the scheduled canary run uses it to prove a newer
runtime works before the pin is bumped.

The selected UDID is the only thing written to stdout. Progress and phase
timings go to stderr so the workflow can capture the UDID with a command
substitution.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

APP_URL = (
    "https://github.com/webdriverio/native-demo-app/releases/download/"
    "v2.2.0/ios.simulator.wdio.native.app.v2.2.0.zip"
)
APP_SHA256 = "84c7efda441f7a8ed37bb1527bae357de8a44a16f878996d52bdfd9d58a8c66a"
APP_BUNDLE_ID = "org.wdiodemoapp"
RUNTIME_PREFIX = "com.apple.CoreSimulator.SimRuntime.iOS-"
DEFAULT_PIN = Path("ci/simulator.json")


@dataclass(frozen=True)
class Device:
    name: str
    udid: str
    runtime_id: str
    version: tuple[int, ...]

    @property
    def runtime(self) -> str:
        return "iOS " + ".".join(str(part) for part in self.version)


def log(message: str) -> None:
    print(f"[simulator] {message}", file=sys.stderr, flush=True)


def run(cmd: list[str], *, timeout: float | None = None) -> None:
    subprocess.run(
        cmd,
        check=True,
        text=True,
        timeout=timeout,
        stdout=sys.stderr,
        stderr=sys.stderr,
    )


def capture(cmd: list[str], *, timeout: float | None = None) -> str:
    return subprocess.run(
        cmd,
        check=True,
        text=True,
        timeout=timeout,
        capture_output=True,
    ).stdout


def runtime_version(runtime_id: str) -> tuple[int, ...]:
    suffix = runtime_id.removeprefix(RUNTIME_PREFIX)
    match = re.match(r"^(\d+(?:-\d+)*)", suffix)
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("-"))


def version_from_text(text: str) -> tuple[int, ...]:
    match = re.search(r"(\d+(?:\.\d+)*)", text or "")
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def load_pin(path: Path) -> dict:
    try:
        pin = json.loads(path.read_text())
    except FileNotFoundError:
        raise SystemExit(f"error: simulator pin not found: {path}")
    except json.JSONDecodeError as error:
        raise SystemExit(f"error: invalid simulator pin {path}: {error}")
    if not pin.get("device") or not pin.get("runtime"):
        raise SystemExit(
            f"error: {path} needs both 'device' and 'runtime', for example "
            '{"device": "iPhone 18 Pro Max", "runtime": "iOS 27.2"}'
        )
    return pin


def available_devices() -> list[Device]:
    output = capture(["xcrun", "simctl", "list", "devices", "available", "-j"], timeout=120)
    devices = json.loads(output)["devices"]
    result = []
    for runtime_id, entries in devices.items():
        if not runtime_id.startswith(RUNTIME_PREFIX):
            continue
        version = runtime_version(runtime_id)
        if not version:
            continue
        for entry in entries:
            if entry.get("isAvailable") and entry.get("name", "").startswith("iPhone"):
                result.append(
                    Device(
                        name=entry["name"],
                        udid=entry["udid"],
                        runtime_id=runtime_id,
                        version=version,
                    )
                )
    if not result:
        raise SystemExit("error: no available iPhone simulators found")
    return result


def select(devices: list[Device], pin: dict | None, latest: bool) -> Device:
    if latest:
        newest = max(device.version for device in devices)
        candidates = [device for device in devices if device.version == newest]
        preferred = [
            device
            for device in candidates
            if pin and device.name == pin.get("device")
        ]
        chosen = (preferred or sorted(candidates, key=lambda device: device.name))[0]
        log(f"latest runtime: {chosen.runtime}")
        if pin:
            pin_version = version_from_text(pin.get("runtime", ""))
            if pin_version and newest > pin_version:
                log(
                    "pin is behind: "
                    f"{pin.get('device')} ({pin.get('runtime')}) -> "
                    f"{chosen.name} ({chosen.runtime})"
                )
            elif pin_version:
                log(f"pin is current: {pin.get('device')} ({pin.get('runtime')})")
        return chosen

    assert pin is not None
    want_version = version_from_text(pin["runtime"])
    matches = [
        device
        for device in devices
        if device.version == want_version and device.name == pin["device"]
    ]
    if matches:
        return matches[0]

    available = sorted({f"{device.name} ({device.runtime})" for device in devices})
    raise SystemExit(
        f"error: pinned simulator {pin['device']} ({pin['runtime']}) is not available.\n"
        f"Available: {', '.join(available)}\n"
        "Update ci/simulator.json or the runner image."
    )


def booted_udids() -> set[str]:
    output = capture(["xcrun", "simctl", "list", "devices", "booted", "-j"], timeout=120)
    devices = json.loads(output)["devices"]
    return {entry["udid"] for entries in devices.values() for entry in entries}


def ensure_booted(device: Device) -> None:
    if device.udid in booted_udids():
        log("simulator already booted")
    else:
        log(f"booting {device.name} ({device.udid})")
        run(["xcrun", "simctl", "boot", device.udid], timeout=300)


def start_autofill_write(udid: str) -> threading.Thread:
    """Start the AutoFill write while the simulator is still booting.

    The first ``simctl spawn`` on a cold simulator can spend minutes waiting
    for services. Retrying in the background overlaps that wait with
    ``bootstatus`` instead of paying for it afterwards. ``verify_autofill``
    is still authoritative once boot completes.
    """
    log("disabling AutoFill while the simulator finishes booting")

    def worker() -> None:
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            try:
                result = subprocess.run(
                    [
                        "xcrun", "simctl", "spawn", udid,
                        "defaults", "write", "com.apple.WebUI",
                        "AutoFillPasswords", "-bool", "false",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                )
            except subprocess.TimeoutExpired:
                continue
            if result.returncode == 0:
                return
            time.sleep(2)
        log("warning: background AutoFill write did not finish; retrying after boot")

    thread = threading.Thread(target=worker, name="autofill", daemon=True)
    thread.start()
    return thread


def read_autofill(udid: str) -> str:
    result = subprocess.run(
        [
            "xcrun", "simctl", "spawn", udid,
            "defaults", "read", "com.apple.WebUI", "AutoFillPasswords",
        ],
        text=True,
        capture_output=True,
        timeout=180,
    )
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def verify_autofill(udid: str) -> None:
    value = read_autofill(udid)
    if value == "0":
        return

    # The write can land before boot finishes and be reset; reapply once booted.
    log(f"AutoFillPasswords is {value!r} after boot; rewriting")
    run(
        [
            "xcrun", "simctl", "spawn", udid,
            "defaults", "write", "com.apple.WebUI", "AutoFillPasswords", "-bool", "false",
        ],
        timeout=180,
    )
    value = read_autofill(udid)
    if value != "0":
        raise SystemExit(f"error: AutoFillPasswords is {value!r}, expected '0'")


def start_download(destination: Path) -> subprocess.Popen:
    log("downloading WDIO demo app")
    return subprocess.Popen(
        [
            "curl", "-fL", "--retry", "3", "--silent", "--show-error",
            "-o", str(destination), APP_URL,
        ],
        stdout=sys.stderr,
        stderr=sys.stderr,
        text=True,
    )


def verify_and_extract(zip_path: Path, workdir: Path) -> Path:
    digest = hashlib.sha256()
    with zip_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != APP_SHA256:
        raise SystemExit(f"error: checksum mismatch for {zip_path}")

    extract_dir = workdir / "extracted"
    run(["ditto", "-x", "-k", str(zip_path), str(extract_dir)], timeout=180)
    apps = [path for path in extract_dir.rglob("*.app") if path.is_dir()]
    if not apps:
        raise SystemExit("error: no .app bundle found in release archive")
    return min(apps, key=lambda path: len(path.parts))


def install_app(udid: str, app_path: Path) -> None:
    log(f"installing {app_path.name}")
    run(["xcrun", "simctl", "install", udid, str(app_path)], timeout=300)
    container = capture(
        ["xcrun", "simctl", "get_app_container", udid, APP_BUNDLE_ID, "app"],
        timeout=120,
    ).strip()
    if not container:
        raise SystemExit("error: app container not found after install")
    log(f"installed at {container}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--latest",
        action="store_true",
        help="Use the newest installed iOS runtime instead of the pin (canary).",
    )
    parser.add_argument(
        "--pin",
        type=Path,
        default=DEFAULT_PIN,
        help="Simulator pin file (default: ci/simulator.json).",
    )
    parser.add_argument(
        "--metadata",
        type=Path,
        help="Write the selected device metadata as JSON.",
    )
    args = parser.parse_args()

    pin = load_pin(args.pin) if args.pin.exists() else None
    if pin is None and not args.latest:
        raise SystemExit(f"error: simulator pin not found: {args.pin}")

    started = time.monotonic()
    device = select(available_devices(), pin, args.latest)
    log(f"selected {device.name} ({device.runtime}): {device.udid}")
    if args.metadata:
        args.metadata.parent.mkdir(parents=True, exist_ok=True)
        args.metadata.write_text(
            json.dumps(
                {
                    "device": device.name,
                    "runtime": device.runtime,
                    "runtime_id": device.runtime_id,
                    "udid": device.udid,
                },
                indent=2,
            )
            + "\n"
        )

    workdir = Path(tempfile.mkdtemp(prefix="wdio-simulator-"))
    download: subprocess.Popen | None = None
    try:
        zip_path = workdir / "wdio.zip"
        download = start_download(zip_path)

        boot_started = time.monotonic()
        ensure_booted(device)
        autofill = start_autofill_write(device.udid)
        try:
            log("waiting for boot status")
            run(["xcrun", "simctl", "bootstatus", device.udid, "-b"], timeout=600)
        finally:
            autofill.join(timeout=60)
        if autofill.is_alive():
            log("warning: background AutoFill writer is still running")
        log(f"boot finished in {time.monotonic() - boot_started:.1f}s")

        if download.wait() != 0:
            raise SystemExit("error: app download failed")
        log(
            "download finished in "
            f"{time.monotonic() - boot_started:.1f}s (overlapped with boot)"
        )
        download = None

        autofill_started = time.monotonic()
        verify_autofill(device.udid)
        log(f"AutoFill verified in {time.monotonic() - autofill_started:.1f}s")

        install_app(device.udid, verify_and_extract(zip_path, workdir))
    finally:
        if download is not None and download.poll() is None:
            download.kill()
        shutil.rmtree(workdir, ignore_errors=True)

    log(f"simulator ready in {time.monotonic() - started:.1f}s")
    print(device.udid)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.TimeoutExpired as error:
        print(f"error: timed out: {error.cmd}", file=sys.stderr)
        sys.exit(1)
    except subprocess.CalledProcessError as error:
        print(
            f"error: command failed ({error.returncode}): {error.cmd}",
            file=sys.stderr,
        )
        sys.exit(1)
