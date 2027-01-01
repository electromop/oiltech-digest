// Вход: без параметров открывает окно, с --auto делает тихий проход (так зовёт системная служба).

import Foundation

/// После входа в систему и пробуждения VPN поднимается не сразу: ждём его до пяти минут.
func vpnComesUp() async -> Bool {
    let fixed = ProcessInfo.processInfo.environment["COLLECTOR_VPN"] != nil
    for _ in 0..<(fixed ? 0 : 20) where !vpnIsOn() { try? await Task.sleep(nanoseconds: 15_000_000_000) }
    return vpnIsOn()
}

func quietPass() async -> Int32 {
    guard let key = Key.read() else { Log.write("ключа нет, откройте программу и вставьте его"); return 0 }
    guard await vpnComesUp() else { Log.write("VPN выключен, сайты без него не открываются, повтор через час"); return 0 }
    // Пока идёт сбор, Mac не засыпает сам и не придерживает программу.
    let activity = ProcessInfo.processInfo.beginActivity(options: .userInitiated, reason: "Сбор статей")
    defer { ProcessInfo.processInfo.endActivity(activity) }
    do {
        switch try await Collector.run(key: key, manual: false) {
        // Всё собрано, ждать до завтра: служба спрашивает каждый час, в журнале это был бы шум.
        case .notNow(let reason, let next): if next == nil { Log.write(reason.lowercased()) }
        case .done(let result):
            Log.write("\(newArticles(result.added)), лент \(result.feeds)" + (result.failed > 0 ? ", не открылось \(result.failed)" : ""))
        }
        return 0
    } catch {
        Log.write("не получилось: \(error.localizedDescription)")
        return 1
    }
}

if CommandLine.arguments.contains("--auto") {
    Task { exit(await quietPass()) }
    dispatchMain()
} else {
    CollectorApp.main()
}
