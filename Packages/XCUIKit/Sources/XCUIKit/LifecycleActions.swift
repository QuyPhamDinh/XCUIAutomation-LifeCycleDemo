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

    public func openAppSwitcher() {
        // A short, slow swipe from the bottom opens the iOS App Switcher.
        let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.99))
        let end = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.48))
        start.press(forDuration: 0.1, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.7)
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

    public func terminateAndRelaunch() {
        app.terminate()
        app.launch()
    }
}
