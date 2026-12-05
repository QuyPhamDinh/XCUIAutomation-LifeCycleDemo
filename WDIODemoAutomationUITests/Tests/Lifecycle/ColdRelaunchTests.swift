import XCTest
import XCUIAutomation
import XCUIKit

@MainActor
final class ColdRelaunchTests: DemoUITestCase {
    func testFormsStateClearsAfterTermination() {
        let forms = FormsScreen(app: app)
        forms.open()
        forms.enter("Draft before kill")
        forms.setSwitch(true)

        LifecycleActions(app: app).terminateAndRelaunch()
        forms.open()

        XCTAssertTrue(forms.isInputEmpty, "Form input should be empty after termination and relaunch")
        XCTAssertFalse(forms.isOn, "Form switch should be off after termination and relaunch")
    }
}
