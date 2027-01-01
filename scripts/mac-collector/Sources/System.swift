// Что программе нужно от Mac: ключ в связке ключей, автозапуск, состояние VPN, журнал.

import Foundation
import Security

let appName = "Добор новостей"
let appLabel = "ru.oiltech-digest.collector"
let appVersion = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "dev"

enum Key {
    private static let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                               kSecAttrService as String: appLabel, kSecAttrAccount as String: "key"]

    static func read() -> String? {
        if let given = ProcessInfo.processInfo.environment["COLLECTOR_KEY"] { return given }
        var found: CFTypeRef?
        let ask = query.merging([kSecReturnData as String: true]) { $1 }
        guard SecItemCopyMatching(ask as CFDictionary, &found) == errSecSuccess, let data = found as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    /// Ключ выглядит как ключ: скопировали его целиком, а не строку вокруг.
    static func looksRight(_ text: String) -> Bool {
        text.range(of: "^mac_[A-Za-z0-9_-]{43}$", options: .regularExpression) != nil
    }

    static func save(_ key: String) -> Bool {
        SecItemDelete(query as CFDictionary)
        let item = query.merging([kSecValueData as String: Data(key.utf8), kSecAttrLabel as String: appName]) { $1 }
        return SecItemAdd(item as CFDictionary, nil) == errSecSuccess
    }

    static func forget() { SecItemDelete(query as CFDictionary) }
}

/// Автозапуск: системная служба зовёт программу при входе и каждый час. Час, который Mac проспал, она догоняет при
/// пробуждении. Идти ли за страницами, каждый раз решает платформа.
enum AutoStart {
    static let minute = 20
    /// Для пробы: файл службы пишется сюда, а самой системе о ней не говорят.
    private static let trial = ProcessInfo.processInfo.environment["COLLECTOR_AGENT"]

    static var file: URL {
        trial.map(URL.init(fileURLWithPath:))
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/LaunchAgents/\(appLabel).plist")
    }

    static var isOn: Bool { FileManager.default.fileExists(atPath: file.path) }

    static func plist(program: String) -> [String: Any] {
        ["Label": appLabel, "ProgramArguments": [program, "--auto"], "RunAtLoad": true,
         "StartCalendarInterval": ["Minute": minute], "ProcessType": "Background"]
    }

    static func turn(on: Bool) throws {
        launchctl("bootout", "gui/\(getuid())/\(appLabel)")
        guard on else {
            if isOn { try FileManager.default.removeItem(at: file) }
            return
        }
        guard let program = Bundle.main.executablePath else { return }
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try PropertyListSerialization.data(fromPropertyList: plist(program: program), format: .xml, options: 0).write(to: file)
        launchctl("bootstrap", "gui/\(getuid())", file.path)
    }

    /// Программу перенесли в другую папку: служба должна звать её по новому адресу.
    static func followTheApp() {
        guard isOn, let saved = NSDictionary(contentsOf: file)?["ProgramArguments"] as? [String],
              saved.first != Bundle.main.executablePath else { return }
        try? turn(on: true)
    }

    private static func launchctl(_ arguments: String...) {
        guard trial == nil else { return }
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        task.arguments = arguments
        task.standardError = FileHandle.nullDevice
        try? task.run()
        task.waitUntilExit()
    }
}

/// VPN включён, если у туннеля есть адрес IPv4. Пустые туннели самой macOS его не имеют.
func vpnIsOn() -> Bool {
    if let given = ProcessInfo.processInfo.environment["COLLECTOR_VPN"] { return given == "1" }
    var list: UnsafeMutablePointer<ifaddrs>?
    guard getifaddrs(&list) == 0 else { return false }
    defer { freeifaddrs(list) }
    var next = list
    while let item = next?.pointee {
        next = item.ifa_next
        guard let address = item.ifa_addr, address.pointee.sa_family == UInt8(AF_INET) else { continue }
        let name = String(cString: item.ifa_name)
        if ["utun", "ppp", "ipsec", "tun", "tap"].contains(where: name.hasPrefix), item.ifa_flags & UInt32(IFF_UP) != 0 { return true }
    }
    return false
}

/// Журнал автозапуска: строка на проход, старое срезается.
enum Log {
    static let file = ProcessInfo.processInfo.environment["COLLECTOR_LOG"].map(URL.init(fileURLWithPath:))
        ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/\(appLabel).log")

    static func write(_ text: String) {
        let clock = DateFormatter()
        clock.dateFormat = "dd.MM.yyyy HH:mm"
        let line = "\(clock.string(from: Date())) \(text)\n"
        print(line, terminator: "")
        let lines = ((try? String(contentsOf: file, encoding: .utf8)) ?? "").split(separator: "\n").suffix(500)
        try? (lines.map { $0 + "\n" }.joined() + line).write(to: file, atomically: true, encoding: .utf8)
    }
}

/// Время платформы: ISO с долями секунды или без них.
func moment(_ text: String?) -> Date? {
    guard let text else { return nil }
    let whole = text.replacingOccurrences(of: "\\.\\d+", with: "", options: .regularExpression)
    return ISO8601DateFormatter().date(from: whole)
}
