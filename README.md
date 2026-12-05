# WDIO demo app iOS UI automation

XCTest/XCUIAutomation suite for the separately distributed WDIO native demo app
(`org.wdiodemoapp`, pinned to v2.2.0). The `LifeCycleDemo` app in this repository is
only a placeholder host so the `WDIODemoAutomation` scheme has something to build.
It is not the app under test.

Current coverage: login, signup, cold relaunch, warm resume after Home, and warm
resume through the iOS App Switcher.

## Architecture

| Layer | Location | Responsibility |
|---|---|---|
| Tests | `WDIODemoAutomationUITests/Tests` | User journeys and outcome assertions |
| Screens | `.../Screens` | Screen state, actions, identifiers (`FormsScreen`, `LoginScreen`), app tabs |
| Components | `.../Screens/Components` | App-specific fragments (none today; generic `TabBar`/`AlertComponent` live in `XCUIKit`) |
| Support | `.../Support` | Demo configuration, base test case, test data, deep-link conveniences |
| XCUIKit | `Packages/XCUIKit` | Reusable waits, screen/tab/deep-link protocols, typing, lifecycle, tab bar, alerts |

Tests never query raw elements directly; they go through a screen or component.
The app under test is launched by bundle identifier, so it must be installed on
the target simulator before the suite runs.

`XCUIKit` is a local Swift package with no dependency on `DemoConfiguration` or
`AppTab`. It can be copied or referenced by another Xcode project, or promoted
to its own repository, without editing the helpers.

## Requirements

- macOS with Xcode 27.x (CI uses Xcode 27.1 on the `xcode-27` runner).
- An iOS simulator, iOS 18.2 or later. CI uses the pinned device and runtime in
  `ci/simulator.json`; at the time of writing that is an iPhone 18 Pro Max on
  iOS 27.2.
- The WDIO demo app **v2.2.0** simulator build, installed on every simulator
  used for testing. The app is not committed to this repository.

## Setup

1. Open `WDIODemoAutomation.xcodeproj` and select the `WDIODemoAutomation` scheme.
2. Download the pinned simulator build:

   ```bash
   curl -fL --retry 3 -o wdio.zip \
     https://github.com/webdriverio/native-demo-app/releases/download/v2.2.0/ios.simulator.wdio.native.app.v2.2.0.zip
   echo '84c7efda441f7a8ed37bb1527bae357de8a44a16f878996d52bdfd9d58a8c66a  wdio.zip' \
     | shasum -a 256 -c -
   ```

   If you intentionally test a newer app release, update this README, the CI
   workflow, and any affected accessibility identifiers together. Release
   versions can change the UI and selectors.
3. Extract the app bundle:

   ```bash
   mkdir -p ~/Downloads/wdio-simulator
   ditto -x -k wdio.zip ~/Downloads/wdio-simulator
   find ~/Downloads/wdio-simulator -type d -name '*.app' -print
   ```

4. Boot a simulator, install the extracted app, and verify the bundle ID:

   ```bash
   xcrun simctl list devices available
   xcrun simctl boot '<SIMULATOR_UDID>'          # skip if already booted
   xcrun simctl bootstatus '<SIMULATOR_UDID>' -b
   xcrun simctl install '<SIMULATOR_UDID>' '/path/to/extracted/app.app'
   xcrun simctl get_app_container '<SIMULATOR_UDID>' org.wdiodemoapp app
   ```

   Install the app on every simulator or simulator clone you test on.

## Project layout

```
WDIODemoAutomation.xcodeproj/     scheme + shared test plans
Packages/XCUIKit/                 local Swift package with reusable UI-test primitives
  Sources/XCUIKit/                Wait, Screen, TabScreen, DeepLinkScreen, typing,
                                  lifecycle actions, generic TabBar, AlertComponent
WDIODemoAutomationUITests/
  Tests/Authentication/           LoginTests, SignupTests
  Tests/Lifecycle/                ColdRelaunchTests, WarmResumeTests
  Screens/                        FormsScreen, LoginScreen, AppTab
  Support/                        DemoConfiguration, DemoUITestCase, TestData,
                                  DemoNavigation (app deep-link convenience)
LifeCycleDemo/                    placeholder host app (not under test)
All.xctestplan / Smoke.xctestplan / Lifecycle.xctestplan
ci/simulator.json                 pinned CI device + runtime
ci/test-durations.json            per-test baseline used to balance CI shards
scripts/prepare-simulator.py      resolve pin, boot, AutoFill, install app
scripts/shard-plan.py             discover classes and bin-pack balanced shards
scripts/test-report.py            xcresult summary + budget warnings
Makefile                          local runner
.github/workflows/ios-ui-tests.yml
```

## Reusing XCUIKit

`Packages/XCUIKit` has no app-specific types. To use it from another Xcode
project, add the package as a local package reference and link the `XCUIKit`
product into the UI test target, then import it:

```swift
import XCUIKit

enum AppTab: String { case home = "Home" }

struct HomeScreen: TabScreen {
    let app: XCUIApplication
    var tab: AppTab { .home }
    var screen: XCUIElement { anyElement("Home-screen") }
}
```

At process startup, configure the package defaults (or let the host's
`DemoConfiguration`-equivalent call this):

```swift
UITestDefaults.configure(
    timeout: 15,
    appSwitcherLabel: "MyApp",
    deepLinkScheme: "myapp",
    resetStateArgument: "-MyAppResetState"
)
```

The package's `TabBar`, `AlertComponent`, `Wait`, screen protocols, typing
helpers, and `LifecycleActions` then work without edits. `DeepLinkRoute` takes
an explicit scheme so it stays app-agnostic; add a small extension when the
host wants a default.

## Test suite

| Plan | Suite | Test | What it proves |
|---|---|---|---|
| All, Smoke | Authentication | `LoginTests.testSuccessfulLogin` | Demo credentials sign in, a `Success` alert appears, and it can be dismissed |
| All, Smoke | Authentication | `SignupTests.testSuccessfulSignup` | Signup with matching passwords succeeds and the `Signed Up` alert can be dismissed |
| All, Lifecycle | Lifecycle | `ColdRelaunchTests.testFormsStateClearsAfterTermination` | Terminating and relaunching the app clears the form draft and resets the switch |
| All, Lifecycle | Lifecycle | `WarmResumeTests.testFormsStateSurvivesHomeAndResume` | A form draft and switch state survive Home then reactivate |
| All, Lifecycle | Lifecycle | `WarmResumeTests.testFormsStateSurvivesAppSwitcher` | A form draft and switch state survive leaving through the App Switcher and returning |

### Authentication tests

`LoginTests.testSuccessfulLogin` opens the Login tab, selects the login form,
types `DemoConfiguration.email` / `DemoConfiguration.password`, submits, asserts
the alert title contains `Success`, then dismisses the alert and waits for it to
disappear.

`SignupTests.testSuccessfulSignup` opens the Login tab, switches to the signup
form, fills a unique email from `TestData.uniqueEmail()` plus the demo password
and confirmation, submits, asserts the alert title contains `Signed Up`, and
dismisses it. The unique account keeps parallel workers and repeated runs from
colliding on shared server-side state.

### Lifecycle tests

The lifecycle tests share the Forms screen setup (`FormsScreen.fillDraft`) but
assert opposite outcomes:

| Scenario | Action | Expected result |
|---|---|---|
| Cold relaunch | `app.terminate()` then `app.launch()` | Draft is empty and the switch is off (state was in memory only) |
| Warm resume via Home | `XCUIDevice.press(.home)`, then `app.activate()` | Draft and switch `on` are preserved |
| Warm resume via App Switcher | Bottom-edge swipe up and hold, tap the `WDIO` app card | Draft and switch `on` are preserved |

Every draft is entered through `typeTextVerified`, which reads the field value
back before the test continues. Whole-value typing keeps the lifecycle tests
fast; the verification and retry keep a dropped character from changing what
the test is asserting.

## Test plans and runner

| Plan | Contents |
|---|---|
| `All` | Every test in `WDIODemoAutomationUITests` |
| `Smoke` | `LoginTests`, `SignupTests` |
| `Lifecycle` | `ColdRelaunchTests`, `WarmResumeTests` |

From the repository root:

```bash
make test        # All
make smoke       # Login + signup
make lifecycle   # Cold relaunch + warm resume
```

The default destination is `iPhone 16 Pro` on iOS 18.2. Override it with an
installed simulator name/OS or a UDID:

```bash
make lifecycle DESTINATION='platform=iOS Simulator,name=iPhone 16 Pro,OS=18.2'
make smoke     DESTINATION='platform=iOS Simulator,id=<SIMULATOR_UDID>'
```

Useful Makefile overrides: `RESULT_DIR`, `RESULT_PATH`, `PLAN`, `PARALLEL`,
`WORKERS`, `RETRY`. `make parallel WORKERS=2` enables Xcode's clone-based
parallel test workers; prepare the base simulator (and install the app) first.
Set `RETRY=YES` to retry failing tests once
(`-retry-tests-on-failure -test-iterations 2`) when investigating flakes.

Each run writes a uniquely named `.xcresult` under `build/test-results`,
including on failure. Open it in Xcode or inspect it with `xcrun xcresulttool`.

Summarize one or more bundles for per-test durations and flake rate:

```bash
python3 scripts/test-report.py \
  --result 'build/test-results/*.xcresult' \
  --output build/test-results
```

The report is printed, and `report.md`/`report.json` are written to
`--output`. Flake detection needs retries, so pair it with `RETRY=YES`.
Failures and flakes are listed before clean passes, and `--slowest` (default 20)
never truncates them: every non-passing or flaky test stays in the markdown
table, with only clean passes beyond the limit collapsed into a
`+N more passing tests` row.

### Repeating a test

A single green run is not evidence that a typing change is stable. Run the same
test several times before trusting it:

```bash
make repeat PLAN=Smoke ONLY=LoginTests REPEAT=5
python3 scripts/repeat-tests.py --only-testing LoginTests --iterations 5 \
  --reset-simulator
```

Each iteration writes `run-NN.xcresult`, `run-NN.log`, and `summary.json` under
`build/repeat/<plan>-<timestamp>/`. The summary prints per-test pass counts,
median/min/max durations, and typing-mode totals (`whole`, `suffix-repair`,
`paced-fallback`, `failed`). `--reset-simulator` reboots the device between runs
to clear a wedged HID/keyboard service. The command exits non-zero if any run
fails. `ONLY` accepts one or more classes or `Class/method` values, for example
`ONLY="LoginTests SignupTests"`. The harness reuses the existing `.xctestrun`;
pass `REPEAT_BUILD=YES` (or `--build`) after changing test code.

`--plan` reads the plan's `selectedTests` from `*.xctestplan` at the repository
root, so `Smoke.xctestplan` and `Lifecycle.xctestplan` are the single source of
truth. Adding `Regression.xctestplan` makes `--plan Regression` work with no
script change. A plan without `selectedTests` (such as `All.xctestplan`) runs
the whole suite. `--build` still builds the shared `All` `.xctestrun`; the plan
filters are applied per iteration with `-only-testing`.

`--project`, `--scheme`, and `--target` default to this repository's values and
can point the same harness at another Xcode project. `--target` also selects
which `testTargets[].selectedTests` entry the plan filter comes from:

```bash
python3 scripts/repeat-tests.py \
  --project Other.xcodeproj --scheme Other --target OtherUITests \
  --plan Smoke --iterations 3
```

The `make repeat` target forwards `PROJECT`, `SCHEME`, and `TARGET`, so
`make repeat PROJECT=Other.xcodeproj SCHEME=Other TARGET=OtherUITests PLAN=Smoke`
does the same thing. Test plans and `build/DerivedData` are discovered next to
the supplied project; pass an absolute path (or a path relative to the repo
root) when the project lives outside this checkout.

Tests slower than `--budget` seconds (default 60) are marked with ⚠ in the
table and listed in `overBudget`. A budget breach is a warning, not a failure,
so slow tests stay visible without failing the run. Pass `--budget 0` to
disable the check. `--steps <dir>` adds CI step timings from `*.timing` files
(`<start-epoch> <end-epoch>`) to the markdown and JSON report.
`--write-durations <path>` writes the per-test median duration baseline consumed
by `scripts/shard-plan.py`. For a retried flake it records the passing attempt,
not the failed attempt plus the retry. `--max-flake-rate <percent>` exits 1 when
the overall flake rate exceeds the threshold, after the Markdown, JSON, and
`$GITHUB_STEP_SUMMARY` outputs are written; omit it to keep flakes visible but
non-fatal.

### Parallel workers and sharding

The decision gate for sharding is test execution above roughly 40% of wall time,
or a suite larger than about 15–20 tests. There are two levers, and CI now uses
both together.

**Parallel workers on one simulator host.** `All.xctestplan` is marked
parallelizable; enable it per run:

```bash
make parallel WORKERS=2 DESTINATION='platform=iOS Simulator,id=<SIMULATOR_UDID>'
```

Xcode clones the base device for each worker. The WDIO app must already be
installed on that base device (the prepare script does it), and tests must not
share device state. Clone startup costs about a minute, so a short shard may
finish on the first clone before the second is ready; the worker gain appears
once a shard has enough test time. `WarmResumeTests.testFormsStateSurvivesAppSwitcher`
drives SpringBoard; keep it in its own shard or exclude it with
`-skip-testing:WDIODemoAutomationUITests/WarmResumeTests/testFormsStateSurvivesAppSwitcher`
while experimenting.

**Balanced shards across CI runners.** Nothing in the workflow names a test
class. The build job runs `scripts/shard-plan.py`, which:

- discovers every class and `test*` method under
  `WDIODemoAutomationUITests/Tests/**/*.swift`, so adding a class needs no YAML
  edit. Files need not be named `*Tests.swift`: a class qualifies when it
  inherits `XCTestCase` directly, through a base class ending in `TestCase` or
  `Tests`, or through another discovered class. Comments and string literals
  are masked before scanning, so commented-out stubs and braces in text cannot
  drop a class from the plan,
- bin-packs classes into 2–4 shards (or `ceil(total_duration /
  target_shard_minutes)`), using the per-test baseline in
  `ci/test-durations.json`; missing durations fall back to an even split. If
  one class exceeds the target shard time on its own, it is split into
  method-level units so it can span shards,
- gives each shard several `-only-testing` targets instead of one class, and
- pulls SpringBoard tests into a serial shard. Detection is automatic: a test
  method that mentions `AppSwitcher` or `springboard`, or that carries a
  `// @serial` or `// serial:` directive in its body or doc comment, runs with
  `-parallel-testing-enabled NO`; everything else is eligible for
  `-parallel-testing-enabled YES -maximum-parallel-testing-workers 2` (3 on a
  larger runner). Use the directive when a test drives system UI through a
  renamed helper or a permission prompt. A class with both kinds of tests is
  selected method-by-method, so the serial test does not drag its whole class
  out of the parallel bucket. Clones are only enabled for shards with at least
  four test methods: on the pinned 3-core runner a two-test shard spawned
  Clone 2, hit `DTServiceHubClient` connection errors, and failed `SignupTests`,
  while clone startup (~1 minute) outweighed the gain. Use `--shards 1` on a
  larger runner to put the whole suite in one shard and exercise the worker
  path.

The plan also prints a per-shard summary and writes `shard-plan.json` and
`test-classes.json` next to the build timings. Preview a plan locally with a
previous report:

```bash
python3 scripts/shard-plan.py --durations build/test-results/report.json
python3 scripts/shard-plan.py --shards 3 --workers 3
```

Refresh `ci/test-durations.json` after a stable CI run; keep the numbers from a
serial run so parallel contention does not inflate the baseline. The `ui-tests`
report also writes `test-durations.json` into the `ios-ui-test-results`
artifact, so a refresh is a copy away.

The build downloads, verifies, and extracts the WDIO app once (cached by the
release SHA-256) and ships it in the same tarball as the `.xctestrun` and test
products. Each shard installs it with `prepare-simulator.py --app-path
build/app --bundle-id "$APP_BUNDLE_ID"`, so no shard spends minutes on the same
`curl`/`ditto` work. The build cache key hashes `Packages` as well as the Xcode
project and test sources, so editing `XCUIKit` rebuilds the test bundle.

A manual dispatch with `mode: parallel` still runs the single-runner control
experiment instead of the shard matrix. `shards` and `workers` control the
balanced plan; the control mode accepts `workers` (1, 2, or 3) and
`skip_app_switcher`.

To run a device matrix, invoke the runner sequentially per prepared simulator:

```bash
for destination in \
  'platform=iOS Simulator,name=iPhone 16 Pro,OS=18.2' \
  'platform=iOS Simulator,name=iPhone 16,OS=18.2'; do
  make lifecycle DESTINATION="$destination" || exit 1
done
```

## Configuration

`Support/DemoConfiguration.swift` reads the test-runner environment once at
startup, so a test plan configuration or `xcodebuild` can point the same suite at
another environment without a code change. Empty or unset variables keep the
demo defaults. From the command line, prefix a variable with `TEST_RUNNER_`;
xcodebuild strips the prefix before the test runner starts:

```bash
TEST_RUNNER_WDIO_TIMEOUT=30 TEST_RUNNER_WDIO_EMAIL=qa@example.com \
  xcodebuild test -project WDIODemoAutomation.xcodeproj \
  -scheme WDIODemoAutomation -testPlan All \
  -destination 'platform=iOS Simulator,name=iPhone 18 Pro Max'
```

`DemoUITestCase.setUpWithError` calls `DemoConfiguration.install()` before the
first wait. That copies `timeout`, `appSwitcherLabel`, `deepLinkScheme`, and
`resetStateArgument` into `XCUIKit.UITestDefaults`, so every helper in the
package uses the configured values without importing `DemoConfiguration`. A host
target that does not use `DemoConfiguration` can call
`UITestDefaults.configure(...)` directly.

| Variable | Default | Purpose |
|---|---|---|
| `WDIO_BUNDLE_ID` | `org.wdiodemoapp` | Target app bundle ID |
| `WDIO_TIMEOUT` | `15` | Default readiness/control timeout in seconds |
| `WDIO_APP_SWITCHER_LABEL` | `WDIO` | SpringBoard App Switcher card label |
| `WDIO_EMAIL` / `WDIO_PASSWORD` | `test@webdriver.io` / `Test1234!` | Seeded login account |
| `WDIO_DEEP_LINK_SCHEME` | `wdio` | Scheme used by `DeepLinkRoute` |
| `WDIO_RESET_STATE` | `1` | Append the reset argument on every launch |
| `WDIO_RESET_ARGUMENT` | `-UITestResetState` | Argument an in-house app reads to clear persisted state |

The external WDIO demo app ignores the reset argument; stateful tests therefore
use unique accounts from `TestData`. Credential values are demo-only. Do not add
production secrets.

### Typing and simulator locale

`typeTextVerified` (`Packages/XCUIKit/Sources/XCUIKit/XCUIElement+VerifiedTyping.swift`) is the default
path for every field. It waits for the keyboard to exist, types the whole value
in one `typeText` call, and reads `value` back. On a mismatch it clears the
field and retries, three attempts by default. If all attempts miss, it clears
once more and falls back to `typeTextWithPacing`, which verifies each character
and remains the slowest, most conservative option.

Whole-value typing avoids one accessibility snapshot per character — the
expensive part on CI — while the read-back and retry keep a dropped character
from becoming a flaky pass. Secure fields report bullets instead of text, so
they are verified by bullet count; the alert assertion after login/signup is
still the semantic check.

Each field logs a marker that the repeat harness counts:

```text
[typing] whole field=input-email chars=17 elapsed=0.60s
[typing] mismatch stage=attempt-1 field=input-email expected="test@..." actual="tst@..."
[typing] paced-fallback field=input-email chars=17 elapsed=13.01s
```

Typing is layout-sensitive: a Vietnamese or AZERTY keyboard can transform or
drop characters, which looks like an intermittent typing bug.
`scripts/prepare-simulator.py` pins `AppleLocale=en_US`, `AppleLanguages`
`[en-US]`, and the en-US QWERTY keyboard before boot, records them in
`--metadata` under `typing`, and repairs an already-booted simulator with
`defaults write`. A mismatch at the first character usually means the keyboard
is not en-US; `typeTextWithPacing` fails with an explicit layout hint instead of
retrying silently.

Input assistance is disabled in the same step, before boot:

- autocorrection, autocapitalization, and spell checking
  (`KeyboardAutocorrection`, `KeyboardAutocapitalization`,
  `KeyboardCheckSpelling`),
- smart punctuation and the double-space period shortcut
  (`KeyboardSmartPunctuation`, `KeyboardPeriodShortcut`),
- the prediction bar and inline completion (`KeyboardPrediction`,
  `KeyboardInlineCompletion`),
- the hardware-keyboard variants, so a host keyboard cannot re-enable them.

These settings are per-layout, so installing or switching a keyboard can turn
them back on. Preparation writes them every run and fails if any value reads
back enabled; `--metadata` records each key plus `input_assist: "off"`.
Password AutoFill is also disabled (`com.apple.WebUI` `AutoFillPasswords`), so
the "Passwords" overlay does not cover a secure field mid-test. Autocorrect and
prediction are the settings that actually rewrite keystrokes; disabling them
removes a failure class that retries cannot fix, because the field reports the
substituted text correctly.

`typeTextWithPacing` is still available for callers that need per-character
verification. Its budget is 15 s per character (`timeoutPerCharacter`), polled
every 0.25 s; the first read is immediate, so text that already matches never
waits. This replaces an earlier 2 s predicate expectation that could expire on
slow CI simulators before the first value read.

Measured locally on the pinned iOS 27.2 simulator, five runs per test:

| Test | Runs | Pass | Median | Phase 0 CI baseline |
|---|---|---|---|---|
| `LoginTests.testSuccessfulLogin` | 5 | 5 | 17.2 s | 27.6 s |
| `SignupTests.testSuccessfulSignup` | 5 | 5 | 19.1 s | 27.2 s |
| `ColdRelaunchTests.testFormsStateClearsAfterTermination` | 5 | 5 | 16.7 s | 49.8 s |
| `WarmResumeTests.testFormsStateSurvivesHomeAndResume` | 5 | 5 | 13.3 s | 34.3 s |
| `WarmResumeTests.testFormsStateSurvivesAppSwitcher` | 5 | 5 | 17.1 s | 34.8 s |

Across 40 typed fields, 38 matched on the first whole-value attempt and two
needed the automatic retry; none needed the paced fallback. CI baselines come
from the Phase 0 runner, so they are directional rather than like-for-like.
After input assistance was disabled, `LoginTests` and the `Lifecycle` plan were
rerun three times each: 12/12 executions and 15/15 fields matched on the first
attempt, with no retries or fallbacks.

The local simulator occasionally wedges its HID service during long repeat
sessions (`Failed to synthesize event: Timed out`, including taps outside
typing). Shut down and boot the device, or use `--reset-simulator`, before
rerunning; it is not a typing failure.

All custom polling goes through `Wait.until`
(`Packages/XCUIKit/Sources/XCUIKit/Wait.swift`), including `waitForHittable`,
`waitForValue`, the app lifecycle checks, and typed-prefix verification.
Presence checks use XCTest's `waitForExistence`/`waitForNonExistence`.

## Conventions

- Every screen is a `@MainActor` struct taking `XCUIApplication`, conforming to
  `Screen` (`Packages/XCUIKit/Sources/XCUIKit/Screen.swift`) and exposing:
  - `screen` plus `waitForReady()`,
  - internal `Identifier` constants so tests and components can reuse them
    instead of duplicating selector literals,
  - actions returning `Bool` and calling `XCTFail` with the caller's
    `#filePath`/`#line` on every failure path.
- Call actions directly (`login.open()`, `forms.fillDraft(...)`) and reserve
  `XCTAssert*` for outcome checks (`forms.isOn`, `waitForReady()`, element
  values). `DemoUITestCase` sets `continueAfterFailure = false`, and each
  action reports its own failure, so wrapping it in `XCTAssertTrue` only
  duplicates the message.
- `Screen.anyElement(_:)` returns `app.descendants(matching: .any)[identifier]`,
  so a screen does not repeat that expression for every identifier.
- A bottom-tab screen conforms to `TabScreen` and adds `tab`. `TabScreen` is
  generic over `Tab: RawRepresentable where Tab.RawValue == String`, so the app
  supplies its own `AppTab` enum (`Screens/AppTab.swift`) and `XCUIKit` never
  needs a case for it. A pushed view or modal sheet conforms only to `Screen`:
  it is entered through a parent action, and that action waits for the
  destination's `waitForReady()`. No fake `AppTab` cases are needed.
- A screen reached by URL conforms to `DeepLinkScreen` and supplies
  `deepLinkURL`; `openViaDeepLink()` launches the app with that route.
  `DeepLinkRoute(scheme:host:path:)` builds URLs consistently; this app adds a
  `DemoNavigation` convenience initializer that supplies
  `DemoConfiguration.deepLinkScheme`.
- Tests call `open()`, `openViaDeepLink()`, or `waitForReady()`; do not wait on
  a screen's `screen` element directly. If readiness means more than the anchor,
  override `waitForReady` in that screen so every test picks up the change.
- Reusable UI fragments (`TabBar`, `AlertComponent`, typing and lifecycle
  helpers) belong in `Packages/XCUIKit`. App-specific fragments stay in
  `Screens/Components`. For the common "assert title, dismiss, wait" flow, use
  `AlertComponent.expectAndDismiss(titleContaining:)` instead of repeating the
  four steps. `AlertButton` is string-backed, so `dismiss(button: "Cancel")` and
  `expectAndDismiss(titleContaining: "Delete?", button: "Delete")` work without
  adding cases to `XCUIKit`.
- Tests only use screens/components and assert outcomes with `XCTAssertTrue`/
  `XCTAssertEqual` plus a message.
- Avoid `sleep`; use `waitForExistence`, `waitForHittable`, `waitForValue`, or
  `typeTextVerified`. Value/state waits are built on `Wait.until`.
- Tests relaunch the app in `setUpWithError` and terminate it in
  `tearDownWithError`. `continueAfterFailure = false`, so the first failure
  stops the test and captures a screenshot + hierarchy attachment.
- When adding a test: `All` picks it up automatically; add it to `Smoke` or
  `Lifecycle` only if it belongs there.

## Adding a new test

The project uses Xcode 27's folder-based target membership: any `.swift` file
placed under `WDIODemoAutomationUITests/` is compiled automatically, so no
manual "Add to target" step is required.

Worked example: add a Home test that verifies the demo tagline is visible.

1. Decide the layer. The Home screen has no screen object yet, so add
   `Screens/HomeScreen.swift`. If the test only reuses an existing screen, skip
   to step 3.

2. Create the screen object. Use `TabScreen` when a bottom tab opens it; that
   supplies `open()` and `waitForReady()`. A pushed view or modal sheet conforms
   only to `Screen` and is entered through a parent action. Keep identifiers
   internal (not `private`) so tests and components can reuse them, and override
   `waitForReady` only when readiness needs more than the anchor:

   ```swift
   // WDIODemoAutomationUITests/Screens/HomeScreen.swift
   import XCTest
   import XCUIAutomation
   import XCUIKit

   @MainActor
   struct HomeScreen: TabScreen {
       enum Identifier {
           static let screen = "Home-screen"
           static let tagline = "Demo app for the appium-boilerplate"
       }

       let app: XCUIApplication
       var tab: AppTab { .home }

       var screen: XCUIElement { anyElement(Identifier.screen) }
       var tagline: XCUIElement { app.staticTexts[Identifier.tagline] }
   }
   ```

   `TabScreen` infers its generic `Tab` from `var tab: AppTab`; add a case to
   `Screens/AppTab.swift` for a new bottom tab. A screen that is not opened by a
   tab conforms only to `Screen`.

   For a pushed or modal destination, keep `struct PickerModalScreen: Screen`
   with `app` and `screen`, then add an action on the parent:

   ```swift
   return PickerModalScreen(app: app).waitForReady()
   ```

   For a URL route, add `struct ItemDetailScreen: DeepLinkScreen` with
   `deepLinkURL` from `DeepLinkRoute(host: "items", path: "/\(itemID)").url`.
   Tests jump directly to it with `openViaDeepLink()`.

   Verify identifiers against the real hierarchy before relying on them: run a
   failing test (or attach `app.debugDescription`) and read the
   `Application hierarchy` attachment, use Xcode's Accessibility Inspector, or
   grep the app bundle's `main.jsbundle` for `testID` values.

3. Write the test class. Create
   `Tests/Home/HomeTests.swift`:

   ```swift
   // WDIODemoAutomationUITests/Tests/Home/HomeTests.swift
   import XCTest
   import XCUIAutomation
   import XCUIKit

   @MainActor
   final class HomeTests: DemoUITestCase {
       func testHomeShowsDemoTagline() {
           let home = HomeScreen(app: app)
           home.open()
           XCTAssertTrue(
               home.tagline.waitForExistence(timeout: UITestDefaults.timeout),
               "Home tagline did not appear"
           )
       }
   }
   ```

   `DemoUITestCase` already launches the app in `setUpWithError` and terminates
   it in `tearDownWithError`, so do not launch or terminate inside the test.

4. Run only the new test while iterating:

   ```bash
   xcodebuild test \
     -project WDIODemoAutomation.xcodeproj \
     -scheme WDIODemoAutomation \
     -testPlan All \
     -destination 'platform=iOS Simulator,id=<SIMULATOR_UDID>' \
     -parallel-testing-enabled NO \
     -only-testing:WDIODemoAutomationUITests/HomeTests/testHomeShowsDemoTagline
   ```

5. Add the test to a focused plan if it belongs there. The `All` plan includes
   everything automatically; `Smoke` and `Lifecycle` use explicit class lists in
   their `.xctestplan` files. Add class names (not method names) to
   `selectedTests` only when the test fits that plan's purpose. Prefer adding a
   new test to `Smoke` only if it is a fast critical path.

6. Confirm the failure path. Temporarily break an assertion (or use a wrong
   identifier), run the test, and check that the `.xcresult` contains the
   `Failure screenshot` and `Application hierarchy` attachments. Restore the
   test afterwards.

7. Run the plan you touched before pushing:

   ```bash
   make test        # or: make smoke / make lifecycle
   ```

   CI runs the `All` plan on push and pull request, so a green local `All` run
   is the closest match to CI.

Checklist for a new test:

- [ ] The test name describes the user-visible behavior, not the implementation.
- [ ] Screen objects contain identifiers and actions; the test contains the
      outcome assertions.
- [ ] Waits are explicit; no `sleep`.
- [ ] Selectors are confirmed against the installed app version (v2.2.0).
- [ ] The test passes locally and in CI, and the focused plan was updated if
      needed.
- [ ] The screen conforms to `TabScreen`, `DeepLinkScreen`, or the base
      `Screen` for a pushed/modal destination; no fake `AppTab` cases.
- [ ] Stateful tests use `TestData` and do not share fixed accounts.
- [ ] Test data is demo-only; no secrets or real accounts.

## Reliability notes

- Text entry is verified per character; long drafts are slow by design. This
  costs roughly 1-2 s per character on CI.
- Clearing a `textView` or any field whose value contains a newline uses the
  edit menu's Select All plus trailing-corner backspaces; single-line fields
  keep the triple-tap path. A new `.textView` test should confirm the edit menu
  appears in the host app's locale before relying on Select All.
- The App Switcher test uses normalized screen coordinates and an
  accessibility label, so re-validate it on new iOS versions and device sizes.
  `LifecycleActions.openAppSwitcher()` waits for the card and retries once via
  `resume()` if the drag lands on Home.
- `LifecycleActions.terminateAndRelaunch()` removes the reset-state launch
  argument by default, so a mid-test relaunch does not erase state the test is
  preserving. Pass `resetState: true` when the relaunch should start clean.
- CI disables simulator password AutoFill (`com.apple.WebUI AutoFillPasswords`)
  before the run; do the same locally if signup tests show the AutoFill sheet.
- `setSwitch` waits for the switch value (`waitForValue("1"/"0")`) instead of
  reading it right after the tap, and `LifecycleActions.resume()` waits for
  `app.state == .runningForeground`.
- Tests depend on the app resetting in-memory state when relaunched; the cold
  relaunch test asserts that behavior.
- `DemoUITestCase` launches each test with `-UITestResetState`, plus
  `UITEST_RUN_ID`, `UITEST_SESSION_ID`, and `UITEST_RESET_STATE` in the
  environment. An in-house app should clear persisted state when it sees the
  reset argument; the external WDIO demo app ignores it.
- Stateful tests must not share a fixed account. Signup uses
  `TestData.uniqueEmail()`; use `TestData.uniqueID()` / `uniqueText()` for other
  server-side or persisted values so parallel clones stay independent. In-memory
  form state is cleared by the termination in `tearDownWithError`.

## GitHub Actions

`.github/workflows/ios-ui-tests.yml` runs on pull requests, pushes to `main`,
manual dispatch, and a weekly schedule (the runtime canary). Feature branches do
not run on both `push` and `pull_request`, so one commit starts one run. It:

1. records runner CPU, disk, and Xcode version to `build/test-results/runner.txt`
   so slow-runner variance is visible in the artifact,
2. `build` selects the pinned simulator without booting (`--no-boot`), uses its
   runtime in the cache key, restores `build/DerivedData`, and builds for a
   generic simulator only on a cache miss. It also restores the WDIO app by
   SHA-256 or downloads and extracts it once, discovers the test classes, plans
   balanced shards, and uploads the `.xctestrun`, test products, and app as one
   tarball. The matrix comes from the plan, so adding a `*Tests.swift` class
   does not require a workflow edit,
3. `shard` fans out the generated matrix. Each job boots its own simulator,
   disables password AutoFill, pins an en-US locale and QWERTY keyboard with
   input assistance off, installs the prebuilt app from the artifact, extracts
   the shared build, and runs several `-only-testing` targets. Shards with at
   least four test methods use `-parallel-testing-enabled YES
   -maximum-parallel-testing-workers 2`; smaller shards run serially because
   clone startup and service-hub pressure outweigh the gain. The App Switcher
   test always runs alone in a serial shard. Every test gets one retry on
   failure,
4. `ui-tests` downloads every shard `.xcresult`, summarizes them together with
   `scripts/test-report.py --result 'artifacts/**/*.xcresult'`, writes per-test
   durations, the flake rate, and over-budget warnings to the workflow summary,
   uploads `ios-ui-test-results`, and fails if the build or any shard failed.
   This job is the stable `ui-tests` status check,
5. a dispatch-only `parallel` mode builds the same products and runs the `All`
   plan on one runner with `-parallel-testing-enabled YES
   -maximum-parallel-testing-workers 2` (or 3), optionally skipping the App
   Switcher test. It is the single-runner control for the shard design.

Build and shard timings are visible per job. The build writes
`build/test-results/steps/build-for-testing.timing`, and the report includes it;
a cache hit skips the build step, so its timing is absent from that run's table.
Shard jobs run concurrently, so their durations stay in the job list instead of
being summed into one number; wall time is the slowest shard, not the sum.

Measured on the pinned runner class (3-core M1, Dec 2026): a cached serial run
spent 3m54s preparing the simulator and 4m42s testing, 11m15s total. A
four-shard Phase 3 run with a cached build and all shards starting together took
9m11s (build 16s, slowest shard 8m36s, report 12s), while each shard spent 4–6m
in `Prepare simulator` under four-way contention. When GitHub queued the shards,
the same workflow took 19m, so the matrix is sensitive to runner availability.

Phase 4 keeps one simulator per shard but removes the per-shard app download
and extraction, balances the classes by measured duration, and lets larger
shards use two Xcode workers. The first Phase 4 CI run (three shards) built in
64s, passed the serial shard in 9m33s and Shard 1 in 11m49s, but Shard 2 failed
after 21m: a two-test shard spawned Clone 2, the clone could not connect its
service hub, and `SignupTests` failed both attempts. The report still merged all
three bundles correctly. The planner now keeps shards with fewer than four test
methods serial; use `--shards 1` or a larger runner to exercise the two-worker
path. After the discovery hardening, run `47251477164` passed all five tests
with zero flakes and no budget breaches in 13m40s end to end: build 32s, Shard 1
8m28s (queued 4m18s for a runner), Shard 2 7m41s, the serial shard 7m45s, and
the report 14s. The slowest test was `ColdRelaunchTests` at 58.9s against the
60s budget. Simulator boot and install still dominate a small suite; a cached
simulator template on a persistent runner is the next lever, but GitHub-hosted
runners are ephemeral, so the workflow does not clone a golden device today.

### Simulator pin

CI does not discover the newest runtime on every run. `ci/simulator.json`
pins the device and runtime, and `scripts/prepare-simulator.py` resolves it to
a UDID. If the runner image no longer contains the pin, the step fails with
the available device/runtime list instead of silently changing coverage.

The workflow also runs on a weekly schedule (and can be dispatched manually
with `latest_runtime: true`). That canary ignores the pin, prepares the newest
installed iOS runtime, and runs the full `All` plan. To bump the pin:

1. trigger the canary and confirm it passes,
2. update `ci/simulator.json`,
3. open a PR so the runtime change is reviewed with the test result.

The pin file may also carry the app and device family, so another target does
not need a script edit:

```json
{
  "device": "iPad Pro 11-inch (M5)",
  "runtime": "iOS 27.2",
  "device_prefix": "iPad",
  "bundle_id": "com.example.app",
  "app_url": "https://example.com/App.zip",
  "app_sha256": "<sha256>"
}
```

CLI flags win over the pin. `prepare-simulator.py` accepts:

| Flag | Default | Purpose |
|---|---|---|
| `--device-prefix` | `iPhone` | Select only simulator names with this prefix (`iPad` for iPad runs) |
| `--bundle-id` | `org.wdiodemoapp` | Bundle ID the installed `.app` must report |
| `--app-url` | pinned WDIO v2.2.0 archive | App archive to download |
| `--app-sha256` | pinned WDIO SHA-256 | Expected archive checksum |

A custom `--app-url` (or a pin's `app_url`) must be paired with its own
`--app-sha256` (or `app_sha256`); the script refuses to verify a different
archive against the pinned WDIO hash.

For example, to prepare an iPad with a different build:

```bash
python3 scripts/prepare-simulator.py \
  --device-prefix iPad --bundle-id com.example.app \
  --app-url https://example.com/App.zip --app-sha256 <sha256> \
  --app-path build/app
```

The workflow reads `APP_BUNDLE_ID` from its environment for the install check
and passes it to `prepare-simulator.py`; change that variable (or the pin) when
pointing CI at another app.

The report marks a test as flaky when an attempt failed but a later attempt
passed, so the flake rate reflects real retries rather than prose notes.

Runner images and simulator versions change; if selectors or the App Switcher
break after a runner update, check the installed app version and iOS runtime
first.

## Run a specific test

```bash
xcodebuild test \
  -project WDIODemoAutomation.xcodeproj \
  -scheme WDIODemoAutomation \
  -testPlan Lifecycle \
  -destination 'platform=iOS Simulator,id=<SIMULATOR_UDID>' \
  -parallel-testing-enabled NO \
  -only-testing:WDIODemoAutomationUITests/WarmResumeTests/testFormsStateSurvivesHomeAndResume
```

Run a whole class by omitting the method:
`-only-testing:WDIODemoAutomationUITests/WarmResumeTests`.

Find the values with:

- Simulator ID: `xcrun simctl list devices available`
- Scheme, plans, targets: `xcodebuild -list` and
  `xcodebuild -showTestPlans -project WDIODemoAutomation.xcodeproj -scheme WDIODemoAutomation`
- Test classes/methods: Xcode's Test navigator or `WDIODemoAutomationUITests/Tests`

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `Failed to launch ... org.wdiodemoapp` | App not installed on that simulator; repeat setup step 4 |
| `After typing [X], expected [X], got [X]` | Value had not settled within the per-character budget; check the attached hierarchy and CI load. Budget is now 15 s |
| Typed text differs at the first character | Simulator keyboard is not en-US; re-run `scripts/prepare-simulator.py` or reboot after pinning, and check the `typing` block in the metadata |
| Typed words come back corrected, capitalized, or with curly quotes | Input assistance was re-enabled (often by installing a keyboard); check `input_assist` in the metadata and re-run `scripts/prepare-simulator.py` |
| A "Passwords" / AutoFill sheet covers the secure field | `AutoFillPasswords` was reset; re-run `scripts/prepare-simulator.py`, which writes it before boot and verifies it |
| `[typing] keyboard-missing` | The software keyboard never appeared; confirm the simulator does not have a hardware keyboard forced on, then rerun with `--reset-simulator` |
| `Failed to synthesize event: Timed out` | The simulator's HID service is wedged; shut down and boot the device (or use `--reset-simulator`) before rerunning |
| Parallel worker cannot launch `org.wdiodemoapp` | The clone was made before the app was installed; prepare the base simulator first (the shard jobs do this), then rerun |
| `No prebuilt app` in a shard | The build job did not produce `build/app`; check its `Download WDIO app` step and the SHA-256 cache key |
| A new test class did not run in CI | Confirm the file is under `WDIODemoAutomationUITests/Tests` and the class has a `test*` method; the planner discovers it from source |
| App Switcher flakes only with parallel workers | The planner isolates tests that mention `AppSwitcher`/`springboard` into the serial shard; confirm the detection still matches after a rename |
| `Missing tab: ...` or screen never appears | App version changed labels/identifiers; verify v2.2.0 and update the screen object |
| `Unable to find a destination` | Default `iPhone 16 Pro, OS=18.2` not installed; pass `DESTINATION=` |
| Parallel run fails to launch the app | Simulator clones do not have the app installed; keep `PARALLEL=NO` or provision clones |

## Security

The credentials in `DemoConfiguration` are public demo values for
`org.wdiodemoapp`. Do not replace them with production accounts or secrets.
