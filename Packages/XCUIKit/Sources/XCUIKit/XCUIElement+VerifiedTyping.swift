import XCTest
import XCUIAutomation

@MainActor
public extension XCUIElement {
    /// Types `text` as a single value, verifies what the field reports, and
    /// clears and retries when the value did not land.
    ///
    /// Sending the whole string avoids one accessibility snapshot per
    /// character, which is the dominant cost of the paced path on CI. The
    /// trade-off is that a slow simulator may drop characters, so every
    /// attempt is read back:
    ///
    /// 1. Tap the field and wait for the keyboard to exist before typing.
    /// 2. Type the whole value and poll `value` until it matches.
    /// 3. On a mismatch, clear the field and retry (three attempts by default).
    /// 4. As a last resort, clear again and type through `typeTextWithPacing`,
    ///    which verifies every character.
    ///
    /// Secure fields report bullets instead of text, so they are verified by
    /// bullet count. The test's own success assertion (for example the alert
    /// after signup) remains the semantic check.
    @discardableResult
    func typeTextVerified(
        _ text: String,
        in app: XCUIApplication,
        attempts: Int = 3,
        timeout: TimeInterval = UITestDefaults.timeout,
        pollInterval: TimeInterval = 0.25,
        file: StaticString = #filePath,
        line: UInt = #line
    ) -> Bool {
        guard tapWhenReady(file: file, line: line) else { return false }
        guard !text.isEmpty else { return true }

        // Typing into a field whose keyboard is still attaching can drop
        // characters or stall event synthesis. Wait for it before sending keys.
        let keyboard = app.keyboards.element
        if !keyboard.waitForExistence(timeout: min(5, timeout)) {
            print("[typing] keyboard-missing field=\(identifier)")
        }

        let started = Date()
        for attempt in 1...max(1, attempts) {
            guard clearText(in: app, timeout: timeout, pollInterval: pollInterval) else {
                reportFailure(
                    "Could not clear \(describe) before typing [\(text)]",
                    file: file,
                    line: line
                )
                return false
            }

            typeText(text)
            // `typeText` blocks until synthesis finishes, so the first read is
            // usually immediate. Keep it bounded so a miss retries quickly;
            // later attempts get the full timeout.
            let window = attempt == 1 ? min(timeout, 5) : timeout
            if waitForFieldText(text, timeout: window, pollInterval: pollInterval) {
                report("whole", characters: text.count, started: started)
                return true
            }
            reportMismatch("attempt-\(attempt)", expected: text, actual: fieldText)
        }

        guard clearText(in: app, timeout: timeout, pollInterval: pollInterval) else {
            reportFailure(
                """
                Typing [\(text)] into \(describe) did not match and the field \
                could not be cleared. Expected [\(text)], got [\(fieldText ?? "<nil>")].
                """,
                file: file,
                line: line
            )
            return false
        }

        guard typeTextWithPacing(
            text,
            timeoutPerCharacter: timeout,
            pollInterval: pollInterval,
            alreadyFocused: true,
            file: file,
            line: line
        ) else {
            return false
        }
        report("paced-fallback", characters: text.count, started: started)
        return true
    }

    /// Paces input into an empty, non-secure text field by verifying each prefix.
    ///
    /// The field's value is polled directly instead of using a predicate
    /// expectation with a fixed timeout: each poll needs an accessibility
    /// snapshot, which can take seconds on a loaded CI simulator, so a short
    /// expectation timeout can expire before the first value is even read.
    @discardableResult
    func typeTextWithPacing(
        _ text: String,
        timeoutPerCharacter: TimeInterval = UITestDefaults.timeout,
        pollInterval: TimeInterval = 0.25,
        alreadyFocused: Bool = false,
        file: StaticString = #filePath,
        line: UInt = #line
    ) -> Bool {
        if !alreadyFocused {
            guard tapWhenReady(file: file, line: line) else { return false }
        }

        var expected = ""
        for character in text {
            expected.append(character)
            typeText(String(character))

            let matched = Wait.until(timeout: timeoutPerCharacter, pollInterval: pollInterval) {
                fieldMatches(expected)
            }
            guard matched else {
                reportFailure(
                    """
                    After typing [\(character)], expected [\(expected)], got \
                    [\(fieldText ?? "<nil>")] in \(describe). \(layoutHint)
                    """,
                    file: file,
                    line: line
                )
                return false
            }
        }
        return true
    }

    // MARK: - Field inspection

    /// The field's text with the empty-field placeholder normalized to "".
    private var fieldText: String? {
        guard let raw = value as? String else { return nil }
        if let placeholder = placeholderValue, raw == placeholder { return "" }
        return raw
    }

    private var isSecureField: Bool {
        elementType == .secureTextField
    }

    private var describe: String {
        identifier.isEmpty ? "\(elementType)" : "field [\(identifier)]"
    }

    private var layoutHint: String {
        "A mismatch at the first character usually means the simulator keyboard "
            + "language or layout is not en-US; see README: Typing and simulator locale."
    }

    private func fieldMatches(_ expected: String) -> Bool {
        guard let actual = fieldText else { return false }
        if isSecureField {
            return masked(actual) && actual.count == expected.count
        }
        return actual == expected
    }

    private func waitForFieldText(
        _ expected: String,
        timeout: TimeInterval,
        pollInterval: TimeInterval
    ) -> Bool {
        Wait.until(timeout: timeout, pollInterval: pollInterval) {
            fieldMatches(expected)
        }
    }

    private func masked(_ value: String) -> Bool {
        !value.isEmpty && value.allSatisfy { $0 == "•" || $0 == "●" }
    }

    // MARK: - Clearing

    /// Clears the field's contents.
    ///
    /// Single-line fields keep the proven triple-tap path unchanged. A text
    /// view or any value containing a newline instead tries Select All from the
    /// edit menu, then backspaces from a caret placed at the field's trailing
    /// corner. The triple tap only selects one paragraph, so it cannot clear a
    /// multi-line value on its own.
    private func clearText(
        in app: XCUIApplication,
        timeout: TimeInterval,
        pollInterval: TimeInterval
    ) -> Bool {
        guard let current = fieldText, !current.isEmpty else { return true }

        if elementType != .textView && !current.contains("\n") {
            tap(withNumberOfTaps: 3, numberOfTouches: 1)
            typeText(XCUIKeyboardKey.delete.rawValue)
            if Wait.until(timeout: timeout, pollInterval: pollInterval, isFieldEmpty) {
                return true
            }

            typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: current.count))
            return Wait.until(timeout: timeout, pollInterval: pollInterval, isFieldEmpty)
        }

        // Gated multi-line path: long-press to open the edit menu and select
        // the whole value, which the triple tap cannot do across paragraphs.
        press(forDuration: 1.0)
        let selectAll = app.menuItems["Select All"].firstMatch
        if selectAll.waitForExistence(timeout: min(2, timeout)), selectAll.isHittable {
            selectAll.tap()
            typeText(XCUIKeyboardKey.delete.rawValue)
            if Wait.until(timeout: min(timeout, 2), pollInterval: pollInterval, isFieldEmpty) {
                return true
            }
        }

        // If the edit menu never appeared (or Select All did not stick), place
        // the caret at the trailing corner and delete everything before it.
        // Padded and rounded fields can miss the exact edge, so inset to 90%.
        let endInset = coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.9))
        for _ in 0..<3 {
            guard let remaining = fieldText, !remaining.isEmpty else { return true }
            endInset.tap()
            typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: remaining.count))
            if Wait.until(timeout: timeout, pollInterval: pollInterval, isFieldEmpty) {
                return true
            }
        }
        return isFieldEmpty()
    }

    private func isFieldEmpty() -> Bool {
        fieldText?.isEmpty ?? true
    }

    // MARK: - Diagnostics

    private func reportMismatch(_ stage: String, expected: String, actual: String?) {
        print(
            "[typing] mismatch stage=\(stage) field=\(identifier) "
                + "expected=\(expected.debugDescription) "
                + "actual=\((actual ?? "<nil>").debugDescription)"
        )
    }

    private func report(_ mode: String, characters: Int, started: Date) {
        let elapsed = Date().timeIntervalSince(started)
        print(
            String(
                format: "[typing] %@ field=%@ chars=%d elapsed=%.2fs",
                mode,
                identifier.isEmpty ? "\(elementType)" : identifier,
                characters,
                elapsed
            )
        )
    }

    private func reportFailure(
        _ message: String,
        file: StaticString,
        line: UInt
    ) {
        XCTFail(message, file: file, line: line)
        print("[typing] failed field=\(identifier) \(message)")
    }
}
