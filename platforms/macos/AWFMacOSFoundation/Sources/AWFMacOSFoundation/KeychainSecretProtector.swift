import CryptoKit
import Foundation
import Security

public enum MacOSSecretProtectorError: Error, Equatable {
    case invalidKeySlot
    case invalidPurpose
    case keyNotProvisioned
    case permissionRequired(OSStatus)
    case keychainUnavailable(OSStatus)
    case ambiguousKeyRecords
    case invalidKeyMaterial
    case invalidEnvelope
    case authenticationFailed
}

public enum MacOSCapabilityState: String {
    case available = "AVAILABLE"
    case unavailable = "UNAVAILABLE"
    case needsPermission = "NEEDS_PERMISSION"
    case degraded = "DEGRADED"
    case unknown = "UNKNOWN"
}

public struct MacOSCapabilityStatus {
    public let state: MacOSCapabilityState
    public let reasonCode: String?
    public let provider: String
}

public struct MacOSKeychainSecretProtector {
    private static let providerName = "apple-keychain-seckeyitem"
    private static let serviceName =
        "com.keng-lap.ai-agent-pc-automation.secret-protection.v1"
    private static let envelopeMagic = Data([0x41, 0x57, 0x46, 0x4D, 0x53, 0x01])
    private static let aadPrefix =
        Data("com.keng-lap.ai-agent-pc-automation\0macos-keychain\0v1\0".utf8)
    private static let keyLength = 32
    private static let nonceAndTagLength = 12 + 16

    let keySlot: String

    public init(keySlot: String = "default") throws {
        guard Self.isValidKeySlot(keySlot) else {
            throw MacOSSecretProtectorError.invalidKeySlot
        }
        self.keySlot = keySlot
    }

    private static func isValidKeySlot(_ value: String) -> Bool {
        guard !value.isEmpty, value.utf8.count <= 64 else {
            return false
        }
        return value.range(
            of: "^[a-z0-9][a-z0-9._-]{0,63}$",
            options: .regularExpression
        ) != nil
    }

    private var baseQuery: [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: Self.serviceName,
            kSecAttrAccount as String: keySlot,
            kSecUseAuthenticationUI as String: kSecUseAuthenticationUIFail
        ]
    }

    private var readQuery: [String: Any] {
        var query = baseQuery
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitAll
        // A background or unattended operation must never display an auth prompt.
        query[kSecUseAuthenticationUI as String] = kSecUseAuthenticationUIFail
        return query
    }

    private func keyRecords() throws -> [Data] {
        var result: CFTypeRef?
        let status = SecItemCopyMatching(readQuery as CFDictionary, &result)

        if status == errSecItemNotFound {
            return []
        }
        guard status == errSecSuccess else {
            throw Self.mapKeychainStatus(status)
        }

        if let records = result as? [Data] {
            return records
        }
        if let record = result as? Data {
            return [record]
        }
        throw MacOSSecretProtectorError.invalidKeyMaterial
    }

    private func loadKey() throws -> SymmetricKey {
        let records = try keyRecords()
        guard !records.isEmpty else {
            throw MacOSSecretProtectorError.keyNotProvisioned
        }
        guard records.count == 1 else {
            throw MacOSSecretProtectorError.ambiguousKeyRecords
        }
        guard records[0].count == Self.keyLength else {
            throw MacOSSecretProtectorError.invalidKeyMaterial
        }
        return SymmetricKey(data: records[0])
    }

    private static func currentProcessAccess() throws -> SecAccess {
        var access: SecAccess?
        let status = SecAccessCreate(
            "AI Agent PC Automation POC master key" as CFString,
            nil,
            &access
        )
        guard status == errSecSuccess, let access else {
            throw mapKeychainStatus(status)
        }
        return access
    }

    private static func mapKeychainStatus(
        _ status: OSStatus
    ) -> MacOSSecretProtectorError {
        if status == errSecInteractionNotAllowed || status == errSecAuthFailed {
            return .permissionRequired(status)
        }
        return .keychainUnavailable(status)
    }

    /// Read-only observation. It never provisions, unlocks, or prompts.
    public func capabilityStatus() -> MacOSCapabilityStatus {
        do {
            _ = try loadKey()
            return MacOSCapabilityStatus(
                state: .available,
                reasonCode: nil,
                provider: Self.providerName
            )
        } catch MacOSSecretProtectorError.keyNotProvisioned {
            return MacOSCapabilityStatus(
                state: .degraded,
                reasonCode: "MASTER_KEY_NOT_PROVISIONED",
                provider: Self.providerName
            )
        } catch MacOSSecretProtectorError.permissionRequired {
            return MacOSCapabilityStatus(
                state: .needsPermission,
                reasonCode: "KEYCHAIN_PERMISSION_REQUIRED",
                provider: Self.providerName
            )
        } catch {
            return MacOSCapabilityStatus(
                state: .unavailable,
                reasonCode: "KEYCHAIN_OPERATION_FAILED",
                provider: Self.providerName
            )
        }
    }

    /// Explicit foreground setup. It never replaces an existing key.
    /// Returns true only when this call created a new key.
    @discardableResult
    public func initialize() throws -> Bool {
        let existing = try keyRecords()
        if !existing.isEmpty {
            guard existing.count == 1 else {
                throw MacOSSecretProtectorError.ambiguousKeyRecords
            }
            guard existing[0].count == Self.keyLength else {
                throw MacOSSecretProtectorError.invalidKeyMaterial
            }
            return false
        }

        let generated = SymmetricKey(size: .bits256)
        let keyData = generated.withUnsafeBytes { Data($0) }
        let access = try Self.currentProcessAccess()
        let attributes: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: Self.serviceName,
            kSecAttrAccount as String: keySlot,
            kSecAttrAccess as String: access,
            kSecValueData as String: keyData
        ]
        let status = SecItemAdd(attributes as CFDictionary, nil)

        if status == errSecDuplicateItem {
            _ = try loadKey()
            return false
        }
        guard status == errSecSuccess else {
            throw Self.mapKeychainStatus(status)
        }
        _ = try loadKey()
        return true
    }

    private static func authenticatedData(for purpose: String) throws -> Data {
        let trimmed = purpose.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, purpose.utf8.count <= 128 else {
            throw MacOSSecretProtectorError.invalidPurpose
        }
        return aadPrefix + Data(purpose.utf8)
    }

    public func protect(_ plaintext: Data, purpose: String) throws -> Data {
        let aad = try Self.authenticatedData(for: purpose)
        let key = try loadKey()
        let sealed = try AES.GCM.seal(plaintext, using: key, authenticating: aad)
        guard let combined = sealed.combined else {
            throw MacOSSecretProtectorError.invalidEnvelope
        }
        return Self.envelopeMagic + combined
    }

    public func unprotect(_ ciphertext: Data, purpose: String) throws -> Data {
        let aad = try Self.authenticatedData(for: purpose)
        guard ciphertext.starts(with: Self.envelopeMagic) else {
            throw MacOSSecretProtectorError.invalidEnvelope
        }
        let combined = Data(ciphertext.dropFirst(Self.envelopeMagic.count))
        guard combined.count >= Self.nonceAndTagLength else {
            throw MacOSSecretProtectorError.invalidEnvelope
        }

        let key = try loadKey()
        do {
            let sealed = try AES.GCM.SealedBox(combined: combined)
            return try AES.GCM.open(sealed, using: key, authenticating: aad)
        } catch {
            throw MacOSSecretProtectorError.authenticationFailed
        }
    }

    // Exposed internally for deterministic cleanup in the package's isolated tests.
    func deleteKeyForTesting() throws {
        let status = SecItemDelete(baseQuery as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw Self.mapKeychainStatus(status)
        }
    }
}
