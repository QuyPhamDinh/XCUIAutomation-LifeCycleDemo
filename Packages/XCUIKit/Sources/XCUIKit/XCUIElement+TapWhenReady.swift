import XCTest
import XCUIAutomation

public extension XCUIElement {
    /// Waits until the element exists and is hittable within `timeout`.
    @MainActor
    func waitForHittable(timeout: TimeInterval = UITestDefaults.timeout) -> Bool {
        Wait.until(timeout: timeout) { self.exists && self.isHittable }
    }

    /// Waits for the element to become hittable, then taps it.
    @MainActor
    @discardableResult
    func tapWhenReady(
        timeout: TimeInterval = UITestDefaults.timeout,
        message: String = "Element did not become hittable",
        file: StaticString = #filePath,
        line: UInt = #line
    ) -> Bool {
        guard waitForHittable(timeout: timeout) else {
            XCTFail(message, file: file, line: line)
            return false
        }
        tap()
        return true
    }

    /// Waits for the element to appear, scrolls `container` upward until it is
    /// hittable, then taps it.
    @MainActor
    @discardableResult
    func scrollToAndTap(
        in container: XCUIElement,
        maxSwipes: Int = 4,
        timeout: TimeInterval = UITestDefaults.timeout,
        message: String = "Element was not reachable",
        file: StaticString = #filePath,
        line: UInt = #line
    ) -> Bool {
        guard waitForExistence(timeout: timeout) else {
            XCTFail(message, file: file, line: line)
            return false
        }

        for _ in 0..<maxSwipes {
            if isHittable {
                tap()
                return true
            }
            container.swipeUp()
        }

        return tapWhenReady(timeout: 1, message: message, file: file, line: line)
    }
}
