import XCTest
import XCUIAutomation

@MainActor
extension XCUIElement {
    /// Paces input into an empty, non-secure text field by verifying each prefix.
    ///
    /// The field's value is polled directly instead of using a predicate
    /// expectation with a fixed timeout: each poll needs an accessibility
    /// snapshot, which can take seconds on a loaded CI simulator, so a short
    /// expectation timeout can expire before the first value is even read.
    @discardableResult
    func typeTextWithPacing(
        _ text: String,
        timeoutPerCharacter: TimeInterval = DemoConfiguration.timeout,
        pollInterval: TimeInterval = 0.1,
        file: StaticString = #filePath,
        line: UInt = #line
    ) -> Bool {
        guard tapWhenReady(file: file, line: line) else { return false }

        var expected = ""
        for character in text {
            expected.append(character)
            typeText(String(character))

            let deadline = Date().addingTimeInterval(timeoutPerCharacter)
            var actual = value as? String
            while actual != expected {
                guard Date() < deadline else {
                    XCTFail(
                        "After typing [\(character)], expected [\(expected)], got [\(actual ?? "<nil>")]",
                        file: file,
                        line: line
                    )
                    return false
                }
                RunLoop.current.run(until: Date().addingTimeInterval(pollInterval))
                actual = value as? String
            }
        }
        return true
    }
}
