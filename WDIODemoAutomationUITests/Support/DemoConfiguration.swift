import Foundation
import XCUIKit

/// Shared values for the demo app.
///
/// Every value can be overridden with a test-runner environment variable, so
/// the same suite can target another environment (or a local build) without a
/// code change. Unset or empty variables keep the demo defaults.
///
/// `XCUIKit` deliberately does not read these variables; it exposes
/// `UITestDefaults` instead. ``install()`` pushes the resolved values into
/// those defaults once per test process.
nonisolated enum DemoConfiguration {
    private static let environment = ProcessInfo.processInfo.environment

    /// App bundle ID (`WDIO_BUNDLE_ID`).
    static var bundleIdentifier: String {
        string("WDIO_BUNDLE_ID", fallback: "org.wdiodemoapp")
    }

    /// Label of the app card in the SpringBoard App Switcher
    /// (`WDIO_APP_SWITCHER_LABEL`).
    static var appSwitcherLabel: String {
        string("WDIO_APP_SWITCHER_LABEL", fallback: "WDIO")
    }

    /// Default wait for screen readiness and controls (`WDIO_TIMEOUT`, seconds).
    static var timeout: TimeInterval {
        timeInterval("WDIO_TIMEOUT", fallback: 15)
    }

    /// Seeded demo account used by login tests (`WDIO_EMAIL`).
    static var email: String {
        string("WDIO_EMAIL", fallback: "test@webdriver.io")
    }

    /// Demo account password (`WDIO_PASSWORD`).
    static var password: String {
        string("WDIO_PASSWORD", fallback: "Test1234!")
    }

    /// URL scheme used by `DeepLinkRoute` (`WDIO_DEEP_LINK_SCHEME`).
    static var deepLinkScheme: String {
        string("WDIO_DEEP_LINK_SCHEME", fallback: "wdio")
    }

    /// Appends `resetStateArgument` to every launch when true
    /// (`WDIO_RESET_STATE`, default true).
    ///
    /// The external demo app ignores the argument. An in-house app should read
    /// it and clear persisted state before showing its first screen.
    static var resetState: Bool {
        boolean("WDIO_RESET_STATE", fallback: true)
    }

    /// Launch argument that asks the app to reset persisted state
    /// (`WDIO_RESET_ARGUMENT`, default `-UITestResetState`).
    static var resetStateArgument: String {
        string("WDIO_RESET_ARGUMENT", fallback: "-UITestResetState")
    }

    /// Pushes the environment-backed values into `XCUIKit`.
    ///
    /// Called once from `DemoUITestCase.setUpWithError`, before any helper
    /// waits or lifecycle actions run. Idempotent, so a suite that calls it
    /// again is harmless.
    static func install() {
        UITestDefaults.configure(
            timeout: timeout,
            appSwitcherLabel: appSwitcherLabel,
            deepLinkScheme: deepLinkScheme,
            resetStateArgument: resetStateArgument
        )
    }

    private static func string(_ key: String, fallback: String) -> String {
        guard let value = environment[key], !value.isEmpty else { return fallback }
        return value
    }

    private static func timeInterval(_ key: String, fallback: TimeInterval) -> TimeInterval {
        guard
            let raw = environment[key],
            let value = TimeInterval(raw),
            value > 0
        else {
            return fallback
        }
        return value
    }

    private static func boolean(_ key: String, fallback: Bool) -> Bool {
        guard let raw = environment[key] else { return fallback }
        switch raw.lowercased() {
        case "1", "true", "yes", "on":
            return true
        case "0", "false", "no", "off":
            return false
        default:
            return fallback
        }
    }
}
