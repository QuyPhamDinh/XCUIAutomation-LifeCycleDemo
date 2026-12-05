/// Bottom tabs in the app under test.
///
/// Add a case when the app grows a tab. `XCUIKit.TabScreen` accepts any
/// `RawRepresentable` whose raw value is the button label, so this enum is the
/// only place that knows the app's tabs.
enum AppTab: String {
    case home = "Home"
    case login = "Login"
    case forms = "Forms"
}
