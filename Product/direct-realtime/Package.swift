// swift-tools-version: 6.0
import Foundation
import PackageDescription

let package = Package(
    name: "DirectRealtimeProbe",
    platforms: [.macOS(.v14)],
    dependencies: [.package(name: "OpenSkydive", path:
        ProcessInfo.processInfo.environment["OPENSKY_SOURCE"] ?? "../../../open-skydive")],
    targets: [
        .executableTarget(name: "DirectRealtimeProbe",
                          dependencies: [.product(name: "AssistantCore", package: "OpenSkydive")],
                          path: "Sources")
    ]
)
