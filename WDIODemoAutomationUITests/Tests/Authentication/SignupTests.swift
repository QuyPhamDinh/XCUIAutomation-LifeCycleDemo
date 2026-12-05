import XCTest
import XCUIAutomation
import XCUIKit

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
        XCTAssertTrue(
            AlertComponent(app: app).expectAndDismiss(titleContaining: "Signed Up"),
            "Signup did not show the expected confirmation alert"
        )
    }
}
