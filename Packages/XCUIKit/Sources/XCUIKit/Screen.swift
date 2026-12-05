import XCTest
import XCUIAutomation

/// Identity and readiness contract shared by every screen object.
///
/// Navigation is intentionally not part of this protocol: tabs, pushed views,
/// modal sheets, and deep links enter screens in different ways. See
/// `Navigation.swift` for `TabScreen` and `DeepLinkScreen`.
@MainActor
public protocol Screen {
    var app: XCUIApplication { get }
    var screen: XCUIElement { get }

    func waitForReady(timeout: TimeInterval) -> Bool
}

public extension Screen {
    /// Waits for the screen's readiness anchor.
    ///
    /// Override when "ready" means more than the anchor, for example an anchor
    /// plus a required control. Tests call this instead of waiting on
    /// `screen` directly.
    func waitForReady(timeout: TimeInterval = UITestDefaults.timeout) -> Bool {
        screen.waitForExistence(timeout: timeout)
    }

    /// Returns the first descendant of any type with `identifier`.
    ///
    /// Most app screens publish a stable accessibility identifier without a
    /// fixed element type, so screens use this instead of repeating
    /// `app.descendants(matching: .any)[identifier]`.
    func anyElement(_ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)[identifier]
    }
}
