import Foundation

/// Process-wide defaults shared by every helper in `XCUIKit`.
///
/// The host test target owns configuration (environment variables, a settings
/// file, and so on) and calls
/// ``configure(timeout:appSwitcherLabel:deepLinkScheme:resetStateArgument:)``
/// once before tests run. Helpers use these values as their default arguments,
/// so extracting `XCUIKit` into another repository does not require editing the
/// helpers themselves.
///
/// The values are written once at startup and then read by tests. They are
/// marked `nonisolated(unsafe)` because XCTest creates one process per suite and
/// nothing mutates them after configuration.
public enum UITestDefaults {
    /// Default wait for screen readiness and controls.
    nonisolated(unsafe) public private(set) static var timeout: TimeInterval = 15

    /// Label of the app card in the SpringBoard App Switcher.
    nonisolated(unsafe) public private(set) static var appSwitcherLabel: String = ""

    /// URL scheme used by deep links.
    nonisolated(unsafe) public private(set) static var deepLinkScheme: String = "app"

    /// Launch argument that asks the app to clear persisted state.
    ///
    /// `LifecycleActions.terminateAndRelaunch` strips this argument by default
    /// so a mid-test relaunch preserves state; hosts configure the same value
    /// they append during their initial launch.
    nonisolated(unsafe) public private(set) static var resetStateArgument: String =
        "-UITestResetState"

    /// Replaces the defaults with host-provided values.
    public static func configure(
        timeout: TimeInterval,
        appSwitcherLabel: String,
        deepLinkScheme: String,
        resetStateArgument: String = "-UITestResetState"
    ) {
        if timeout > 0 {
            self.timeout = timeout
        }
        self.appSwitcherLabel = appSwitcherLabel
        self.deepLinkScheme = deepLinkScheme
        self.resetStateArgument = resetStateArgument
    }
}
