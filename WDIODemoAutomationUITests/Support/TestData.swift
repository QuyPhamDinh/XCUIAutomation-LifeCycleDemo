import Foundation

/// Generates values that are unique per test-runner process.
///
/// Stateful tests must not share an account or seed value: Xcode can run them
/// in parallel clones, and a fixed email makes one worker race another. Use
/// these helpers for signup and any test that creates server-side state.
nonisolated enum TestData {
    /// Stable for this test-runner process, shared by every test in it.
    static let runID = uniqueID()

    /// A lowercase UUID without dashes, suitable for logs and identifiers.
    static func uniqueID() -> String {
        UUID().uuidString
            .lowercased()
            .replacingOccurrences(of: "-", with: "")
    }

    /// A unique, valid-looking email on the demo domain.
    static func uniqueEmail(prefix: String = "ui") -> String {
        "\(prefix).\(String(uniqueID().prefix(16)))@webdriver.io"
    }

    /// A unique short text value for form drafts and similar inputs.
    static func uniqueText(prefix: String = "draft") -> String {
        "\(prefix) \(String(uniqueID().prefix(8)))"
    }
}
