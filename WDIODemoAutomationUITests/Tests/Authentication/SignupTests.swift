import XCTest
import XCUIAutomation
import XCUIKit

@MainActor
final class SignupTests: DemoUITestCase {
    func testSuccessfulSignup() {
        let login = LoginScreen(app: app)
        login.open()
        let email = TestData.uniqueEmail()
        login.signUp(
            email: email,
            password: DemoConfiguration.password,
            confirm: DemoConfiguration.password
        )
        AlertComponent(app: app).expectAndDismiss(titleContaining: "Signed Up")
    }
}
