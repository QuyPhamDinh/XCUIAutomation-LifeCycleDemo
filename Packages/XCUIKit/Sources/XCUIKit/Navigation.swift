import Foundation
import XCTest
import XCUIAutomation

/// A screen reached by selecting a bottom tab.
///
/// `Tab` is the app's own tab enum, so `XCUIKit` never needs to know an app's
/// tabs. Any `RawRepresentable` with a `String` raw value works:
///
/// ```swift
/// enum AppTab: String { case home = "Home" }
/// struct HomeScreen: TabScreen { let app: XCUIApplication; var tab: AppTab { .home } }
/// ```
@MainActor
public protocol TabScreen: Screen {
    associatedtype Tab: RawRepresentable where Tab.RawValue == String

    var tab: Tab { get }

    func open(file: StaticString, line: UInt) -> Bool
}

public extension TabScreen {
    /// Selects the screen's tab and waits until it is ready.
    @discardableResult
    func open(file: StaticString = #filePath, line: UInt = #line) -> Bool {
        guard TabBar<Tab>(app: app).open(tab, file: file, line: line) else { return false }
        guard waitForReady() else {
            XCTFail(
                "\(Self.self) did not become ready after selecting tab \(tab.rawValue)",
                file: file,
                line: line
            )
            return false
        }
        return true
    }
}

/// A screen reached directly through a URL instead of walking the UI.
@MainActor
public protocol DeepLinkScreen: Screen {
    var deepLinkURL: URL { get }

    func openViaDeepLink(file: StaticString, line: UInt) -> Bool
}

public extension DeepLinkScreen {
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

/// Builds URLs in a caller-supplied deep-link scheme.
///
/// The scheme is explicit so the route type stays reusable across apps; a host
/// target usually adds a convenience initializer that supplies its configured
/// scheme. Screens keep their own route knowledge, for example
/// `DeepLinkRoute(scheme: "demo", host: "items", path: "/\(itemID)").url`.
public struct DeepLinkRoute: Equatable {
    public let url: URL

    public init(_ url: URL) {
        self.url = url
    }

    public init(
        scheme: String,
        host: String,
        path: String = "",
        queryItems: [URLQueryItem] = []
    ) {
        var components = URLComponents()
        components.scheme = scheme
        components.host = host
        components.path = path
        components.queryItems = queryItems.isEmpty ? nil : queryItems
        guard let url = components.url else {
            preconditionFailure("Invalid deep link route: \(scheme)://\(host)\(path)")
        }
        self.url = url
    }
}
