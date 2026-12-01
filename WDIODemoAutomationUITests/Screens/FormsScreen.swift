import XCTest
import XCUIAutomation

@MainActor
struct FormsScreen: Screen {
    enum Identifier {
        static let screen = "Forms-screen"
        static let textInput = "text-input"
        static let toggle = "switch"
    }

    /// The text field reports its placeholder as `value` while empty.
    static let emptyPlaceholder = "Type something"
    static let switchOnValue = "1"
    static let switchOffValue = "0"

    let app: XCUIApplication
    var tab: AppTab { .forms }

    var screen: XCUIElement { app.descendants(matching: .any)[Identifier.screen] }
    var input: XCUIElement { app.textFields[Identifier.textInput] }
    var toggle: XCUIElement { app.switches[Identifier.toggle] }

    @discardableResult
    func enter(_ text: String, file: StaticString = #filePath, line: UInt = #line) -> Bool {
        guard input.tapWhenReady(file: file, line: line) else { return false }
        input.typeText(text)
        return true
    }

    @discardableResult
    func fillDraft(_ text: String, file: StaticString = #filePath, line: UInt = #line) -> Bool {
        guard input.typeTextWithPacing(text, file: file, line: line) else { return false }
        return setSwitch(true, file: file, line: line)
    }

    var inputValue: String {
        input.value as? String ?? ""
    }

    var isInputEmpty: Bool {
        let value = inputValue
        return value.isEmpty || value == Self.emptyPlaceholder
    }

    var isOn: Bool {
        (toggle.value as? String) == Self.switchOnValue
    }

    @discardableResult
    func setSwitch(_ on: Bool, file: StaticString = #filePath, line: UInt = #line) -> Bool {
        guard toggle.waitForHittable(timeout: DemoConfiguration.timeout) else {
            XCTFail("Switch did not become hittable", file: file, line: line)
            return false
        }
        if isOn != on {
            toggle.tap()
        }
        let expectedValue = on ? Self.switchOnValue : Self.switchOffValue
        guard toggle.waitForValue(expectedValue, timeout: DemoConfiguration.timeout) else {
            XCTFail("Switch did not turn \(on ? "on" : "off")", file: file, line: line)
            return false
        }
        return true
    }
}
