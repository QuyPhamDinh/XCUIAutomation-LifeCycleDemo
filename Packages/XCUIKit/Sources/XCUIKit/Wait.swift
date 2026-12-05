import Foundation

/// Polling primitive used by every custom wait in the test suite.
///
/// XCTest's `waitForExistence`/`waitForNonExistence` handle presence checks.
/// Everything else (hittability, element values, app state, typed prefixes)
/// goes through `Wait.until`, which evaluates the condition once before
/// sleeping and then re-checks live state. A fixed `XCTNSPredicateExpectation`
/// timeout can expire before its first evaluation on a loaded CI simulator
/// because each evaluation needs an accessibility snapshot.
@MainActor
public enum Wait {
    /// Evaluates `condition` immediately, then every `pollInterval` seconds
    /// until it returns `true` or `timeout` elapses.
    public static func until(
        timeout: TimeInterval = UITestDefaults.timeout,
        pollInterval: TimeInterval = 0.25,
        _ condition: () -> Bool
    ) -> Bool {
        precondition(pollInterval > 0, "pollInterval must be positive")

        let deadline = Date().addingTimeInterval(timeout)
        while true {
            if condition() { return true }
            guard Date() < deadline else { return false }
            RunLoop.current.run(until: Date().addingTimeInterval(pollInterval))
        }
    }
}
