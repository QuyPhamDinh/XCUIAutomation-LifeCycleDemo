import XCTest
import XCUIAutomation

/// A button on a system alert dialog.
///
/// This is a string-backed value type rather than a closed enum, so a host app
/// can dismiss any title without editing `XCUIKit`:
///
/// ```swift
/// AlertComponent(app: app).dismiss(button: "Cancel")
/// AlertComponent(app: app).expectAndDismiss(titleContaining: "Delete?", button: "Delete")
/// ```
public struct AlertButton: RawRepresentable, ExpressibleByStringLiteral, Hashable, Sendable {
    public let rawValue: String

    public init(rawValue: String) {
        self.rawValue = rawValue
    }

    public init(_ title: String) {
        self.rawValue = title
    }

    public init(stringLiteral value: String) {
        self.rawValue = value
    }

    /// The standard "OK" button.
    public static let ok = AlertButton("OK")
}

/// An alert or confirmation dialog.
@MainActor
public struct AlertComponent {
    public let app: XCUIApplication

    public init(app: XCUIApplication) {
        self.app = app
    }

    public var alert: XCUIElement { app.alerts.firstMatch }
    public var title: String { alert.label }

    public func waitForExistence(timeout: TimeInterval = UITestDefaults.timeout) -> Bool {
        alert.waitForExistence(timeout: timeout)
    }

    @discardableResult
    public func dismiss(
        button: AlertButton = .ok,
        file: StaticString = #filePath,
        line: UInt = #line
    ) -> Bool {
        alert.buttons[button.rawValue].tapWhenReady(
            message: "Missing alert button: \(button.rawValue)",
            file: file,
            line: line
        )
    }

    public func waitForDismissal(timeout: TimeInterval = UITestDefaults.timeout) -> Bool {
        alert.waitForNonExistence(timeout: timeout)
    }

    /// Asserts the alert appeared with the expected title, dismisses it, and
    /// waits for dismissal.
    ///
    /// This keeps the common login/signup outcome flow to one assertion instead
    /// of repeating `waitForExistence` → `title.contains` → `dismiss` →
    /// `waitForDismissal` in every test.
    @discardableResult
    public func expectAndDismiss(
        titleContaining expected: String,
        button: AlertButton = .ok,
        timeout: TimeInterval = UITestDefaults.timeout,
        file: StaticString = #filePath,
        line: UInt = #line
    ) -> Bool {
        guard alert.waitForExistence(timeout: timeout) else {
            XCTFail(
                "Expected alert containing \"\(expected)\" did not appear",
                file: file,
                line: line
            )
            return false
        }
        guard title.contains(expected) else {
            XCTFail(
                "Unexpected alert \"\(title)\"; expected it to contain \"\(expected)\"",
                file: file,
                line: line
            )
            return false
        }
        guard dismiss(button: button, file: file, line: line) else { return false }
        guard waitForDismissal(timeout: timeout) else {
            XCTFail("Alert did not dismiss", file: file, line: line)
            return false
        }
        return true
    }
}
