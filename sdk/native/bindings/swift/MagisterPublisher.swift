import CMagister
import Foundation

/// One publisher per visible surface. Calls are synchronous.
public final class MagisterPublisher {
    public enum Failure: Error { case open, closed, seed, patch, heartbeat }
    private let lock = NSLock()
    private var handle: OpaquePointer?

    public init(directory: String) throws {
        guard !directory.utf8.contains(0), let publisher = magister_open(directory) else {
            throw Failure.open
        }
        handle = publisher
    }

    public func seed(width: Int, height: Int, children: [[String: Any]]) throws -> Int64 {
        let json = try encode(["size": [width, height], "children": children])
        let sequence = try use { magister_seed($0, json) }
        guard sequence > 0 else { throw Failure.seed }
        return sequence
    }

    public func patch(base: Int64, edits: [[String: Any]]) throws -> Int64 {
        let json = try encode(edits)
        let sequence = try use { magister_patch($0, base, json) }
        guard sequence > 0 else { throw Failure.patch }
        return sequence
    }

    public func heartbeat() throws {
        guard try use({ magister_heartbeat($0) }) == 1 else { throw Failure.heartbeat }
    }

    public func close() {
        lock.lock()
        defer { lock.unlock() }
        if let handle { magister_close(handle) }
        handle = nil
    }

    deinit { close() }

    private func use<T>(_ body: (OpaquePointer) -> T) throws -> T {
        lock.lock()
        defer { lock.unlock() }
        guard let handle else { throw Failure.closed }
        return body(handle)
    }

    private func encode(_ value: Any) throws -> String {
        String(decoding: try JSONSerialization.data(withJSONObject: value), as: UTF8.self)
    }
}
