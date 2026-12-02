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
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path

APP_URL = (
    "https://github.com/webdriverio/native-demo-app/releases/download/"
    "v2.2.0/ios.simulator.wdio.native.app.v2.2.0.zip"
)
APP_SHA256 = "84c7efda441f7a8ed37bb1527bae357de8a44a16f878996d52bdfd9d58a8c66a"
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


def ensure_booted(device: Device, already_booted: bool) -> None:
    if already_booted:
        log("simulator already booted")
        return
    log(f"booting {device.name} ({device.udid})")
    run(["xcrun", "simctl", "boot", device.udid], timeout=300)


def preferences_dir(udid: str) -> Path:
    return (
        Path.home()
        / "Library/Developer/CoreSimulator/Devices"
        / udid
        / "data/Library/Preferences"
    )


def autofill_plist(udid: str) -> Path:
    return preferences_dir(udid) / "com.apple.WebUI.plist"


def global_preferences_plist(udid: str) -> Path:
    return preferences_dir(udid) / ".GlobalPreferences.plist"


def keyboard_preferences_plist(udid: str) -> Path:
    return preferences_dir(udid) / "com.apple.keyboard.preferences.plist"


def plist_bool(path: Path, key: str) -> str | None:
    result = subprocess.run(
        ["plutil", "-extract", key, "raw", "-o", "-", str(path)],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def disable_autofill_preboot(device: Device) -> None:
    """Disable AutoFill before boot by editing the simulator's preference file.

    The first ``simctl spawn`` on a cold simulator can spend minutes waiting
    for services. Writing the plist while the device is shut down avoids that
    wait; the simulator reads the value during boot.
    """
    path = autofill_plist(device.udid)
    path.parent.mkdir(parents=True, exist_ok=True)
    set_result = subprocess.run(
        ["/usr/libexec/PlistBuddy", "-c", "Set :AutoFillPasswords false", str(path)],
        text=True,
        capture_output=True,
    )
    if set_result.returncode != 0:
        run(
            [
                "/usr/libexec/PlistBuddy", "-c",
                "Add :AutoFillPasswords bool false", str(path),
            ],
            timeout=60,
        )
    value = plist_bool(path, "AutoFillPasswords")
    if value != "false":
        raise SystemExit(
            f"error: could not disable AutoFill before boot (value={value!r})"
        )
    log("AutoFill disabled in the simulator preferences before boot")


def read_live_autofill(udid: str) -> str:
    result = subprocess.run(
        [
            "xcrun", "simctl", "spawn", udid,
            "defaults", "read", "com.apple.WebUI", "AutoFillPasswords",
        ],
        text=True,
        capture_output=True,
        timeout=300,
    )
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def configure_autofill_live(udid: str) -> None:
    log("setting AutoFill through the booted simulator")
    run(
        [
            "xcrun", "simctl", "spawn", udid,
            "defaults", "write", "com.apple.WebUI", "AutoFillPasswords", "-bool", "false",
        ],
        timeout=300,
    )
    value = read_live_autofill(udid)
    if value != "0":
        raise SystemExit(f"error: AutoFillPasswords is {value!r}, expected '0'")


def plist_buddy(path: Path, command: str) -> None:
    subprocess.run(
        ["/usr/libexec/PlistBuddy", "-c", command, str(path)],
        text=True,
        capture_output=True,
    )


def ensure_plist(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        run(["plutil", "-create", "xml1", str(path)], timeout=60)


def plist_set_string(path: Path, key: str, value: str) -> None:
    plist_buddy(path, f"Delete :{key}")
    plist_buddy(path, f"Add :{key} string {value}")


def plist_set_array(path: Path, key: str, values: list[str]) -> None:
    plist_buddy(path, f"Delete :{key}")
    plist_buddy(path, f"Add :{key} array")
    for index, value in enumerate(values):
        plist_buddy(path, f"Add :{key}:{index} string {value}")


def plist_json(path: Path, key: str) -> object | None:
    result = subprocess.run(
        ["plutil", "-extract", key, "json", "-o", "-", str(path)],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


EN_US_KEYBOARD = "en_US@sw=QWERTY;hw=Automatic"


def configure_typing_preboot(device: Device) -> None:
    """Pin an en-US keyboard and locale before boot.

    UI text entry is layout-sensitive: a Vietnamese or AZERTY keyboard can
    transform or drop characters, which shows up as intermittent typing
    failures. Like the AutoFill preference, these files are written while the
    device is shut down so the values are in place when the keyboard service
    starts.
    """
    globals_path = global_preferences_plist(device.udid)
    keyboard_path = keyboard_preferences_plist(device.udid)
    ensure_plist(globals_path)
    ensure_plist(keyboard_path)

    plist_set_string(globals_path, "AppleLocale", "en_US")
    plist_set_string(globals_path, "AKLastLocale", "en_US")
    plist_set_array(globals_path, "AppleLanguages", ["en-US"])
    plist_set_array(globals_path, "ApplePasscodeKeyboards", ["en_US"])
    plist_set_array(keyboard_path, "KeyboardsCurrentAndNext", [EN_US_KEYBOARD])
    plist_buddy(keyboard_path, "Delete :DictationLanguagesEnabled")
    plist_buddy(keyboard_path, "Add :DictationLanguagesEnabled dict")
    plist_buddy(keyboard_path, "Add :DictationLanguagesEnabled:en_US bool true")

    locale = plist_bool(globals_path, "AppleLocale")
    languages = plist_json(globals_path, "AppleLanguages")
    keyboards = plist_json(keyboard_path, "KeyboardsCurrentAndNext")
    if locale != "en_US" or languages != ["en-US"] or keyboards != [EN_US_KEYBOARD]:
        raise SystemExit(
            "error: could not pin the en-US keyboard before boot "
            f"(locale={locale!r}, languages={languages!r}, keyboards={keyboards!r})"
        )
    log("typing environment pinned to en-US before boot")


def read_typing_plists(udid: str) -> dict[str, str]:
    """Read the pinned values from disk; this is fast and survives a slow boot."""
    languages = plist_json(global_preferences_plist(udid), "AppleLanguages")
    keyboards = plist_json(keyboard_preferences_plist(udid), "KeyboardsCurrentAndNext")
    return {
        "locale": plist_bool(global_preferences_plist(udid), "AppleLocale") or "",
        "languages": " ".join(languages) if isinstance(languages, list) else "",
        "keyboards": " ".join(keyboards) if isinstance(keyboards, list) else "",
    }


def typing_environment_ok(environment: dict[str, str]) -> bool:
    keyboards = environment.get("keyboards", "")
    return "en_US" in keyboards and "Telex" not in keyboards


def read_typing_environment(udid: str) -> dict[str, str]:
    script = (
        "printf 'locale='; defaults read NSGlobalDomain AppleLocale 2>/dev/null; "
        "printf 'languages='; "
        "defaults read NSGlobalDomain AppleLanguages 2>/dev/null | tr -d '\\n'; echo; "
        "printf 'keyboards='; "
        "defaults read com.apple.keyboard.preferences KeyboardsCurrentAndNext "
        "2>/dev/null | tr -d '\\n'; echo"
    )
    try:
        output = capture(
            ["xcrun", "simctl", "spawn", udid, "/bin/sh", "-c", script],
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        log("warning: timed out reading the simulator keyboard preferences")
        return {}

    environment: dict[str, str] = {}
    for line in output.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            environment[key] = value.strip()
    return environment


def configure_typing_live(udid: str) -> None:
    commands = [
        ["NSGlobalDomain", "AppleLocale", "-string", "en_US"],
        ["NSGlobalDomain", "AKLastLocale", "-string", "en_US"],
        ["NSGlobalDomain", "AppleLanguages", "-array", "en-US"],
        ["NSGlobalDomain", "ApplePasscodeKeyboards", "-array", "en_US"],
        ["com.apple.keyboard.preferences", "KeyboardsCurrentAndNext", "-array", EN_US_KEYBOARD],
    ]
    for command in commands:
        run(["xcrun", "simctl", "spawn", udid, "defaults", "write", *command], timeout=300)


def ensure_typing_environment(udid: str) -> dict[str, str]:
    environment = read_typing_plists(udid)
    if typing_environment_ok(environment):
        log("typing environment verified: en-US keyboard")
        return environment

    log("typing environment is not en-US; applying live preferences")
    configure_typing_live(udid)
    environment = read_typing_environment(udid)
    if typing_environment_ok(environment):
        log("typing environment set to en-US")
    else:
        log(
            "warning: could not confirm an en-US keyboard; reboot the simulator "
            "before running UI tests if typing fails at the first character"
        )
    return environment


def download_app(destination: Path) -> None:
    log("downloading WDIO demo app")
    run(
        [
            "curl", "-fL", "--retry", "3", "--silent", "--show-error",
            "-o", str(destination), APP_URL,
        ],
        timeout=600,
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


def start_app_prep(workdir: Path) -> Future[Path]:
    """Download, verify, and extract the app while the simulator boots.

    Extraction is disk-heavy and measured over two minutes on a loaded runner,
    so it runs on its own thread instead of after ``bootstatus``. The result
    is awaited right before install; failures propagate through the future.
    """

    def worker() -> Path:
        zip_path = workdir / "wdio.zip"
        download_app(zip_path)
        log("verifying and extracting the app")
        app = verify_and_extract(zip_path, workdir)
        log(f"app ready: {app.name}")
        return app

    future: Future[Path] = Future()

    def runner() -> None:
        try:
            future.set_result(worker())
        except BaseException as error:  # re-raised by future.result()
            future.set_exception(error)

    threading.Thread(target=runner, name="app-prep", daemon=True).start()
    return future


def try_install(udid: str, app_path: Path) -> str | None:
    result = subprocess.run(
        ["xcrun", "simctl", "install", udid, str(app_path)],
        text=True,
        capture_output=True,
        timeout=600,
    )
    if result.returncode == 0:
        return None
    message = (result.stderr or result.stdout).strip()
    return message.splitlines()[-1] if message else f"exit {result.returncode}"


def start_install(udid: str, app: Future[Path], boot_started: float) -> Future[None]:
    """Install the app while the simulator is still booting.

    ``simctl install`` blocks until the device accepts the request instead of
    failing fast, and it only needs the device in the ``Booted`` state rather
    than a fully finished boot. Running it in parallel with ``bootstatus``
    therefore hides most of the install (over two minutes on a loaded runner)
    behind the boot.
    """
    future: Future[None] = Future()

    def worker() -> None:
        app_path = app.result()
        deadline = time.monotonic() + 600
        attempts = 0
        last_error = "timed out"
        while time.monotonic() < deadline:
            attempts += 1
            error = try_install(udid, app_path)
            if error is None:
                log(
                    f"accepted {app_path.name} on attempt {attempts} at "
                    f"{time.monotonic() - boot_started:.1f}s after boot started"
                )
                return
            last_error = error
            if attempts == 1 or attempts % 10 == 0:
                log(f"install attempt {attempts} not ready yet: {error}")
            time.sleep(2)
        raise SystemExit(f"error: app install did not succeed: {last_error}")

    def runner() -> None:
        try:
            future.set_result(worker())
        except BaseException as error:  # re-raised by future.result()
            future.set_exception(error)

    threading.Thread(target=runner, name="app-install", daemon=True).start()
    return future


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
    try:
        booted_before = device.udid in booted_udids()
        if not booted_before:
            disable_autofill_preboot(device)
            configure_typing_preboot(device)

        app = start_app_prep(workdir)

        boot_started = time.monotonic()
        ensure_booted(device, booted_before)
        install = start_install(device.udid, app, boot_started)
        log("waiting for boot status")
        run(["xcrun", "simctl", "bootstatus", device.udid, "-b"], timeout=600)
        log(f"boot finished in {time.monotonic() - boot_started:.1f}s")

        autofill_started = time.monotonic()
        if booted_before:
            configure_autofill_live(device.udid)
        else:
            value = plist_bool(autofill_plist(device.udid), "AutoFillPasswords")
            if value != "false":
                log("preboot AutoFill value was not preserved; falling back")
                configure_autofill_live(device.udid)
        log(f"AutoFill verified in {time.monotonic() - autofill_started:.1f}s")

        typing_started = time.monotonic()
        typing = ensure_typing_environment(device.udid)
        log(f"typing environment checked in {time.monotonic() - typing_started:.1f}s")
        if args.metadata:
            metadata = json.loads(args.metadata.read_text())
            metadata["typing"] = typing
            args.metadata.write_text(json.dumps(metadata, indent=2) + "\n")

        install.result()
        log(
            "app install confirmed in "
            f"{time.monotonic() - boot_started:.1f}s (overlapped with boot)"
        )
    finally:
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
