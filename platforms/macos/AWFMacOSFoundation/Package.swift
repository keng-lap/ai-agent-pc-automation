// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "AWFMacOSFoundation",
    platforms: [.macOS(.v13)],
    products: [
        .library(
            name: "AWFMacOSFoundation",
            targets: ["AWFMacOSFoundation"]
        )
    ],
    targets: [
        .target(name: "AWFMacOSFoundation"),
        .testTarget(
            name: "AWFMacOSFoundationTests",
            dependencies: ["AWFMacOSFoundation"]
        )
    ]
)
