import Foundation
import Security
import XCTest
@testable import AWFMacOSFoundation

final class KeychainSecretProtectorTests: XCTestCase {
    private var protector: MacOSKeychainSecretProtector!

    override func setUpWithError() throws {
        protector = try MacOSKeychainSecretProtector(
            keySlot: "test.\(UUID().uuidString.lowercased())"
        )
    }

    override func tearDownWithError() throws {
        try protector.deleteKeyForTesting()
        protector = nil
    }

    func testMissingKeyIsDegradedAndProtectDoesNotProvision() throws {
        XCTAssertEqual(protector.capabilityStatus().state, .degraded)
        XCTAssertEqual(
            protector.capabilityStatus().reasonCode,
            "MASTER_KEY_NOT_PROVISIONED"
        )

        XCTAssertThrowsError(
            try protector.protect(Data("synthetic-secret".utf8), purpose: "test.auth")
        ) { error in
            XCTAssertEqual(
                error as? MacOSSecretProtectorError,
                .keyNotProvisioned
            )
        }
        XCTAssertEqual(protector.capabilityStatus().state, .degraded)
    }

    func testExplicitInitializationIsIdempotentAndPurposeBound() throws {
        XCTAssertTrue(try protector.initialize())
        XCTAssertFalse(try protector.initialize())
        XCTAssertEqual(protector.capabilityStatus().state, .available)

        let plaintext = Data("synthetic-ci-secret-only".utf8)
        let ciphertext = try protector.protect(
            plaintext,
            purpose: "test.authenticator.v1"
        )

        XCTAssertTrue(ciphertext.starts(with: Data([0x41, 0x57, 0x46, 0x4D, 0x53, 0x01])))
        XCTAssertEqual(
            try protector.unprotect(ciphertext, purpose: "test.authenticator.v1"),
            plaintext
        )
        XCTAssertThrowsError(
            try protector.unprotect(ciphertext, purpose: "test.other-purpose")
        ) { error in
            XCTAssertEqual(
                error as? MacOSSecretProtectorError,
                .authenticationFailed
            )
        }
    }

    func testModifiedCiphertextFailsAuthentication() throws {
        try protector.initialize()
        let ciphertext = try protector.protect(
            Data("synthetic-payload".utf8),
            purpose: "test.tamper"
        )
        var modified = ciphertext
        modified[modified.count - 1] ^= 0x01

        XCTAssertThrowsError(
            try protector.unprotect(modified, purpose: "test.tamper")
        ) { error in
            XCTAssertEqual(
                error as? MacOSSecretProtectorError,
                .authenticationFailed
            )
        }
    }

    func testInvalidPurposeIsRejectedBeforeKeychainAccess() throws {
        XCTAssertThrowsError(
            try protector.protect(Data("synthetic-payload".utf8), purpose: "   ")
        ) { error in
            XCTAssertEqual(
                error as? MacOSSecretProtectorError,
                .invalidPurpose
            )
        }
        XCTAssertEqual(protector.capabilityStatus().state, .degraded)
    }

    func testLockedKeychainReturnsPermissionStateWithoutPrompt() throws {
        try protector.initialize()
        guard
            let keychainPath = ProcessInfo.processInfo.environment[
                "AWF_MACOS_POC_KEYCHAIN_PATH"
            ],
            let keychainPassword = ProcessInfo.processInfo.environment[
                "AWF_MACOS_POC_KEYCHAIN_PASSWORD"
            ],
            !keychainPath.isEmpty,
            !keychainPassword.isEmpty
        else {
            XCTFail("Isolated CI Keychain configuration is missing.")
            return
        }

        func runSecurity(_ arguments: [String]) throws {
            let command = Process()
            command.executableURL = URL(fileURLWithPath: "/usr/bin/security")
            command.arguments = arguments
            try command.run()
            command.waitUntilExit()
            XCTAssertEqual(command.terminationStatus, 0)
        }

        let interactionStatus = SecKeychainSetUserInteractionAllowed(false)
        XCTAssertEqual(interactionStatus, errSecSuccess)
        defer {
            _ = SecKeychainSetUserInteractionAllowed(true)
            let unlock = Process()
            unlock.executableURL = URL(fileURLWithPath: "/usr/bin/security")
            unlock.arguments = [
                "unlock-keychain",
                "-p",
                keychainPassword,
                keychainPath
            ]
            try? unlock.run()
            unlock.waitUntilExit()
        }

        try runSecurity(["lock-keychain", keychainPath])
        let status = protector.capabilityStatus()
        XCTAssertEqual(status.state, .needsPermission)
        XCTAssertEqual(status.reasonCode, "KEYCHAIN_PERMISSION_REQUIRED")
    }

    func testInvalidKeySlotIsRejected() {
        XCTAssertThrowsError(try MacOSKeychainSecretProtector(keySlot: "../bad"))
        XCTAssertThrowsError(try MacOSKeychainSecretProtector(keySlot: ""))
    }
}

final class ProcessLifecycleTests: XCTestCase {
    func testFixedChildProcessCanBeObservedAndTerminatedWithoutShell() throws {
        let child = Process()
        child.executableURL = URL(fileURLWithPath: "/bin/sleep")
        child.arguments = ["30"]
        try child.run()

        XCTAssertTrue(child.isRunning)
        child.terminate()
        child.waitUntilExit()

        XCTAssertFalse(child.isRunning)
        XCTAssertEqual(child.terminationReason, .uncaughtSignal)
    }
}
