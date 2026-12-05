import XCTest
import XCUIAutomation
import XCUIKit

@MainActor
class DemoUITestCase: XCTestCase {
    var app: XCUIApplication!
    private(set) var testSessionID = TestData.uniqueID()

    var bundleIdentifier: String { DemoConfiguration.bundleIdentifier }
    var readyElement: XCUIElement { TabBar<AppTab>(app: app).element(for: .home) }
    var readinessFailureMessage: String { "The app did not become ready after launch." }

    override func setUpWithError() throws {
        DemoConfiguration.install()
        continueAfterFailure = false
        testSessionID = TestData.uniqueID()
        app = XCUIApplication(bundleIdentifier: bundleIdentifier)
        configureForTest(app)
        app.launch()
        XCTAssertTrue(readyElement.waitForExistence(timeout: UITestDefaults.timeout),
                      readinessFailureMessage)
    }

    override func tearDownWithError() throws {
        app?.terminate()
        app = nil
    }

    /// Applies the per-test launch contract.
    ///
    /// The reset argument lets an in-house target clear its persisted state
    /// before the first screen appears. The external WDIO demo app ignores the
    /// argument, so stateful tests also use `TestData.uniqueEmail()` for
    /// accounts; in-memory form state is cleared by the termination in
    /// `tearDownWithError`.
    func configureForTest(_ app: XCUIApplication) {
        if DemoConfiguration.resetState {
            app.launchArguments.append(DemoConfiguration.resetStateArgument)
        }
        app.launchEnvironment["UITEST_RUN_ID"] = TestData.runID
        app.launchEnvironment["UITEST_SESSION_ID"] = testSessionID
        app.launchEnvironment["UITEST_RESET_STATE"] = DemoConfiguration.resetState ? "1" : "0"
    }

    override func record(_ issue: XCTIssue) {
        if issue.type == .assertionFailure || issue.type == .uncaughtException {
            let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
            screenshot.name = "Failure screenshot"
            screenshot.lifetime = .keepAlways
            add(screenshot)
            if let app {
                let hierarchy = XCTAttachment(string: app.debugDescription)
                hierarchy.name = "Application hierarchy"
                hierarchy.lifetime = .keepAlways
                add(hierarchy)
            }
        }
        super.record(issue)
    }
}
