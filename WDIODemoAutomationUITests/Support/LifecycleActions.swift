import XCTest
import XCUIAutomation

@MainActor
struct LifecycleActions {
    let app: XCUIApplication

    @discardableResult
    func sendToBackground(file: StaticString = #filePath, line: UInt = #line) -> Bool {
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
    func resume(file: StaticString = #filePath, line: UInt = #line) -> Bool {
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

    func openAppSwitcher() {
        // A short, slow swipe from the bottom opens the iOS App Switcher.
        let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.99))
        let end = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.48))
        start.press(forDuration: 0.1, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.7)
    }

    @discardableResult
    func resumeFromAppSwitcher(file: StaticString = #filePath, line: UInt = #line) -> Bool {
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let card = springboard.otherElements.matching(
            NSPredicate(format: "label CONTAINS[c] %@", DemoConfiguration.appSwitcherLabel)
        ).firstMatch
        return card.tapWhenReady(
            message: "App card matching \(DemoConfiguration.appSwitcherLabel) did not appear in the App Switcher",
            file: file,
            line: line
        )
    }

    func terminateAndRelaunch() {
        app.terminate()
        app.launch()
    }
}
