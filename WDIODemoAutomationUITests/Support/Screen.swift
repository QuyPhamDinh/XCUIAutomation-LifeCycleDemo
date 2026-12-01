import XCTest
import XCUIAutomation

/// Contract shared by every screen object.
///
/// Screens own their identifiers and expose one readiness anchor (`screen`).
/// Readiness and navigation live here so tests never re-implement them.
@MainActor
protocol Screen {
    var app: XCUIApplication { get }
    var screen: XCUIElement { get }
    var tab: AppTab { get }

    func waitForReady(timeout: TimeInterval) -> Bool
    func open(file: StaticString, line: UInt) -> Bool
}

extension Screen {
    /// Waits for the screen's readiness anchor.
    ///
    /// Override when "ready" means more than the anchor, for example an anchor
    /// plus a required control. Tests call this instead of waiting on
    /// `screen` directly.
    func waitForReady(timeout: TimeInterval = DemoConfiguration.timeout) -> Bool {
        screen.waitForExistence(timeout: timeout)
    }

    /// Selects the screen's tab and waits until it is ready.
    func open(file: StaticString = #filePath, line: UInt = #line) -> Bool {
        guard TabBar(app: app).open(tab, file: file, line: line) else { return false }
        return waitForReady()
    }
}
