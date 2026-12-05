import XCTest
import XCUIAutomation

public extension XCUIElement {
    /// Waits until the element's value equals `expected`.
    ///
    /// Uses `Wait.until` so a slow accessibility snapshot cannot expire the
    /// check before the value is read.
    @MainActor
    func waitForValue(
        _ expected: String,
        timeout: TimeInterval = UITestDefaults.timeout,
        pollInterval: TimeInterval = 0.25
    ) -> Bool {
        Wait.until(timeout: timeout, pollInterval: pollInterval) {
            (self.value as? String) == expected
        }
    }
}
