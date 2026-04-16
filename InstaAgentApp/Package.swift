// swift-tools-version: 5.9
import PackageDescription
let package = Package(
    name: "InstaAgentApp",
    platforms: [.macOS(.v13)],
    targets: [
        .executableTarget(name: "InstaAgentApp", path: "Sources/InstaAgentApp")
    ]
)
