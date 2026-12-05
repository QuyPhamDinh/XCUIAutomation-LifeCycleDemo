// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "XCUIKit",
    platforms: [
        .iOS(.v18),
    ],
    products: [
        .library(name: "XCUIKit", targets: ["XCUIKit"]),
    ],
    targets: [
        .target(
            name: "XCUIKit",
            swiftSettings: [
                .swiftLanguageMode(.v5),
            ]
        ),
    ]
)
