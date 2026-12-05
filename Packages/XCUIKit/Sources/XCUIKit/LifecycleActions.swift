import XCTest
import XCUIAutomation

/// Background, resume, App Switcher, and relaunch actions for the app under
/// test.
@MainActor
public struct LifecycleActions {
    public let app: XCUIApplication
    public let appSwitcherLabel: String

    /// Creates lifecycle actions for `app`.
    ///
    /// `appSwitcherLabel` is the accessibility label of the app's card in the
    /// SpringBoard App Switcher. Hosts normally configure it through
    /// ``UITestDefaults``; pass it explicitly when a test needs a different app.
    public init(
        app: XCUIApplication,
        appSwitcherLabel: String = UITestDefaults.appSwitcherLabel
    ) {
        self.app = app
        self.appSwitcherLabel = appSwitcherLabel
    }

    @discardableResult
    public func sendToBackground(file: StaticString = #filePath, line: UInt = #line) -> Bool {
        XCUIDevice.shared.press(.home)
        guard Wait.until({
            app.state == .runningBackground || app.state == .runningBackgroundSuspended
        }) else {
            XCTFail(
                "The app did not enter the background (state: \(String(describing: app.state)))",
                file: file,
                line: line
            )
            return false
        }
        return true
    }

    @discardableResult
    public func resume(file: StaticString = #filePath, line: UInt = #line) -> Bool {
        app.activate()
        guard Wait.until({ app.state == .runningForeground }) else {
            XCTFail(
                "The app did not return to the foreground after resume (state: \(String(describing: app.state)))",
                file: file,
                line: line
            )
            return false
        }
        return true
    }

    /// Opens the iOS App Switcher and waits for the app's card.
    ///
    /// The drag is the same one verified on iOS 27.2. If it lands on Home
    /// instead, `resume()` brings the app back and the drag is retried once.
    @discardableResult
    public func openAppSwitcher(
        attempts: Int = 2,
        file: StaticString = #filePath,
        line: UInt = #line
    ) -> Bool {
        guard !appSwitcherLabel.isEmpty else {
            XCTFail(
                "appSwitcherLabel is empty; call UITestDefaults.configure(appSwitcherLabel:) "
                    + "or pass appSwitcherLabel: to LifecycleActions",
                file: file,
                line: line
            )
            return false
        }
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let card = springboard.otherElements.matching(
            NSPredicate(format: "label CONTAINS[c] %@", appSwitcherLabel)
        ).firstMatch
        for attempt in 1...max(1, attempts) {
            let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.99))
            let end = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.48))
            start.press(
                forDuration: 0.1,
                thenDragTo: end,
                withVelocity: .slow,
                thenHoldForDuration: 0.7
            )
            if card.waitForExistence(timeout: min(5, UITestDefaults.timeout)) {
                return true
            }
            if attempt < attempts {
                _ = resume(file: file, line: line)
            }
        }
        XCTFail(
            "App Switcher did not show a card matching \(appSwitcherLabel)",
            file: file,
            line: line
        )
        return false
    }

    @discardableResult
    public func resumeFromAppSwitcher(
        file: StaticString = #filePath,
        line: UInt = #line
    ) -> Bool {
        guard !appSwitcherLabel.isEmpty else {
            XCTFail(
                "appSwitcherLabel is empty; call UITestDefaults.configure(appSwitcherLabel:) "
                    + "or pass appSwitcherLabel: to LifecycleActions",
                file: file,
                line: line
            )
            return false
        }
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let card = springboard.otherElements.matching(
            NSPredicate(format: "label CONTAINS[c] %@", appSwitcherLabel)
        ).firstMatch
        return card.tapWhenReady(
            message: "App card matching \(appSwitcherLabel) did not appear in the App Switcher",
            file: file,
            line: line
        )
    }

    /// Terminates and relaunches the app.
    ///
    /// A mid-test relaunch should not repeat the suite's reset-state launch
    /// argument, because that erases state the test is trying to preserve.
    /// The argument is removed by default; pass `resetState: true` when the
    /// relaunch is meant to start clean.
    public func terminateAndRelaunch(
        resetState: Bool = false,
        resetStateArgument: String = UITestDefaults.resetStateArgument
    ) {
        app.terminate()
        if resetState {
            if !resetStateArgument.isEmpty,
               !app.launchArguments.contains(resetStateArgument) {
                app.launchArguments.append(resetStateArgument)
            }
            app.launchEnvironment["UITEST_RESET_STATE"] = "1"
        } else {
            if !resetStateArgument.isEmpty {
                app.launchArguments.removeAll { $0 == resetStateArgument }
            }
            app.launchEnvironment["UITEST_RESET_STATE"] = "0"
        }
        app.launch()
    }
}
