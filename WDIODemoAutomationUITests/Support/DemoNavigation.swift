import Foundation
import XCUIKit

/// Demo-app conveniences on top of the reusable `XCUIKit` types.
extension DeepLinkRoute {
    /// Builds a route in the demo app's configured deep-link scheme.
    init(host: String, path: String = "", queryItems: [URLQueryItem] = []) {
        self.init(
            scheme: DemoConfiguration.deepLinkScheme,
            host: host,
            path: path,
            queryItems: queryItems
        )
    }
}
