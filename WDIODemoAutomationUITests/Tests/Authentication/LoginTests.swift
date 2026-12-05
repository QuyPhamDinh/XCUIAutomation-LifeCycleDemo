import XCTest
import XCUIAutomation
import XCUIKit

@MainActor
final class LoginTests: DemoUITestCase {
    func testSuccessfulLogin() {
        let login = LoginScreen(app: app)
        login.open()
        login.login()
        AlertComponent(app: app).expectAndDismiss(titleContaining: "Success")
    }
}
