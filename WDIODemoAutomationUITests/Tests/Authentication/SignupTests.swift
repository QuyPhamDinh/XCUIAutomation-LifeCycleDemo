import XCTest
import XCUIAutomation

@MainActor
final class SignupTests: DemoUITestCase {
    func testSuccessfulSignup() {
        let login = LoginScreen(app: app)
        XCTAssertTrue(login.open(), "Login screen did not appear")
        let email = TestData.uniqueEmail()
        XCTAssertTrue(
            login.signUp(email: email, password: DemoConfiguration.password, confirm: DemoConfiguration.password),
            "Signup submission failed for \(email)"
        )
        let alert = AlertComponent(app: app)
        XCTAssertTrue(alert.waitForExistence(), "Expected alert did not appear")
        XCTAssertTrue(alert.title.contains("Signed Up"), "Unexpected alert: \(alert.title)")
        XCTAssertTrue(alert.dismiss(), "Could not dismiss alert")
        XCTAssertTrue(alert.waitForDismissal(), "Alert did not dismiss")
    }
}
