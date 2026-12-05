import XCTest
import XCUIAutomation
import XCUIKit

@MainActor
final class LoginTests: DemoUITestCase {
    func testSuccessfulLogin() {
        let login = LoginScreen(app: app)
        XCTAssertTrue(login.open(), "Login screen did not appear")
        XCTAssertTrue(login.login(), "Login submission failed")
        XCTAssertTrue(
            AlertComponent(app: app).expectAndDismiss(titleContaining: "Success"),
            "Login did not show the expected success alert"
        )
    }
}
