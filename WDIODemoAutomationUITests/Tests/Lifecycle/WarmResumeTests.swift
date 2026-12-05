import XCTest
import XCUIAutomation
import XCUIKit

@MainActor
final class WarmResumeTests: DemoUITestCase {
    func testFormsStateSurvivesHomeAndResume() {
        let forms = FormsScreen(app: app)
        let lifecycle = LifecycleActions(app: app)
        forms.open()
        XCTAssertTrue(forms.isInputEmpty)
        forms.setSwitch(false)
        let draft = "Draft before switching"
        forms.fillDraft(draft)

        lifecycle.sendToBackground()
        lifecycle.resume()

        XCTAssertTrue(forms.waitForReady(), "Forms screen did not reappear after Home")
        XCTAssertEqual(forms.inputValue, "Draft before switching")
        XCTAssertTrue(forms.isOn)
    }

    func testFormsStateSurvivesAppSwitcher() {
        let forms = FormsScreen(app: app)
        forms.open()
        let draft = "iOS draft"
        forms.fillDraft(draft)

        let lifecycle = LifecycleActions(app: app)
        lifecycle.openAppSwitcher()
        lifecycle.resumeFromAppSwitcher()

        XCTAssertTrue(forms.waitForReady(), "Forms screen did not reappear after App Switcher")
        XCTAssertEqual(forms.inputValue, "iOS draft")
        XCTAssertTrue(forms.isOn)
    }
}
