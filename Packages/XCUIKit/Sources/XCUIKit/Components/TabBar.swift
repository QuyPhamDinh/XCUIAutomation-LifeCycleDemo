import XCTest
import XCUIAutomation

/// A bottom tab bar supplied by the host app.
///
/// The tab type is generic over any `RawRepresentable` `String` enum, so the
/// same component works for a different app without adding cases to a shared
/// enum.
@MainActor
public struct TabBar<Tab: RawRepresentable> where Tab.RawValue == String {
    public let app: XCUIApplication

    public init(app: XCUIApplication) {
        self.app = app
    }

    public func element(for tab: Tab) -> XCUIElement {
        app.buttons[tab.rawValue]
    }

    @discardableResult
    public func open(
        _ tab: Tab,
        file: StaticString = #filePath,
        line: UInt = #line
    ) -> Bool {
        element(for: tab).tapWhenReady(
            message: "Missing tab: \(tab.rawValue)",
            file: file,
            line: line
        )
    }
}
