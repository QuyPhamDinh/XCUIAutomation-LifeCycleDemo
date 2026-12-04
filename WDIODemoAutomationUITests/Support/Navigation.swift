import Foundation
import XCTest
import XCUIAutomation

/// A screen reached by selecting a bottom tab.
@MainActor
protocol TabScreen: Screen {
    var tab: AppTab { get }

    func open(file: StaticString, line: UInt) -> Bool
}

extension TabScreen {
    /// Selects the screen's tab and waits until it is ready.
    @discardableResult
    func open(file: StaticString = #filePath, line: UInt = #line) -> Bool {
        guard TabBar(app: app).open(tab, file: file, line: line) else { return false }
        return waitForReady()
    }
}

/// A screen reached directly through a URL instead of walking the UI.
@MainActor
protocol DeepLinkScreen: Screen {
    var deepLinkURL: URL { get }

    func openViaDeepLink(file: StaticString, line: UInt) -> Bool
}

extension DeepLinkScreen {
    /// Opens the screen's URL and waits for its readiness anchor.
    @discardableResult
    func openViaDeepLink(file: StaticString = #filePath, line: UInt = #line) -> Bool {
        app.open(deepLinkURL)
        guard waitForReady() else {
            XCTFail(
                "Screen did not become ready for deep link \(deepLinkURL)",
                file: file,
                line: line
            )
            return false
        }
        return true
    }
}

/// Builds URLs in the app's deep-link scheme.
///
/// Screens keep their own route knowledge, for example
/// `DeepLinkRoute(host: "items", path: "/\(itemID)").url`.
nonisolated struct DeepLinkRoute: Equatable {
    let url: URL

    init(_ url: URL) {
        self.url = url
    }

    init(host: String, path: String = "", queryItems: [URLQueryItem] = []) {
        var components = URLComponents()
        components.scheme = DemoConfiguration.deepLinkScheme
        components.host = host
        components.path = path
        components.queryItems = queryItems.isEmpty ? nil : queryItems
        guard let url = components.url else {
            preconditionFailure("Invalid deep link route: \(host)\(path)")
        }
        self.url = url
    }
}
