// Что показывает окно: сайты, принесённые статьи, ход сбора.

import AppKit
import SwiftUI

@MainActor
final class Model: ObservableObject {
    struct Site: Identifiable, Equatable {
        let host: String
        var feeds: Int
        var added = 0
        var trouble: String?
        var seen = true
        /// Сколько лент пройдено в идущем сборе; nil: сбор сюда не заходит или не идёт.
        var passed: Int?
        var id: String { host }
    }

    /// Полоса под шапкой: беда или просто ответ платформы.
    struct Note: Equatable { let text: String; var calm = false }

    static let shared = Model()

    @Published var key = Key.read()
    @Published var vpn = vpnIsOn()
    @Published var auto = AutoStart.isOn
    @Published var sites: [Site] = []
    @Published var articles: [Article] = []
    @Published var running = false
    /// Сбор идёт, но ведёт его автозапуск: окно только следит за ним.
    @Published var elsewhere = false
    @Published var current: String?
    @Published var title = "Загружаю"
    @Published var detail = " "
    @Published var note: Note?
    @Published private(set) var nextAt: Date?
    private var work: Task<Void, Never>?
    private var watch: Task<Void, Never>?
    private var serviceAfterWork = false

    func refresh() async {
        vpn = vpnIsOn()
        auto = AutoStart.isOn
        guard let key, !running else { return }
        do {
            let status = try await Platform(key: key).status()
            if running { return }
            show(status)
        } catch {
            if running { return }
            (title, detail) = ("Нет связи с платформой", "Статьи на экране с прошлого раза")
            if articles.isEmpty { detail = " " }
            note = Note(text: error.localizedDescription)
        }
    }

    private func show(_ status: Status) {
        elsewhere = status.last?.running ?? false
        watch?.cancel()
        if elsewhere { watch = Task { try? await Task.sleep(nanoseconds: 4_000_000_000); if !Task.isCancelled { await refresh() } } }
        nextAt = status.paused ? nil : max(moment(status.next_at) ?? Date(), Date())
        sites = status.sites.map { Site(host: $0.host, feeds: $0.feeds, added: $0.added, trouble: $0.trouble, seen: $0.seen) }
        articles = status.articles
        note = status.paused ? Note(text: "Сбор выключен на платформе. Включить его можно на экране «Источники».") : nil
        guard let last = status.last else {
            (title, detail) = ("Ещё не собирали", "Первый сбор займёт несколько минут")
            return
        }
        let time = when(moment(last.started_at))
        if elsewhere {
            (title, detail) = ("Идёт автосбор", "Начат \(time), " + (last.added > 0 ? newArticles(last.added) : "нового пока нет"))
        } else if last.added > 0 {
            (title, detail) = (newArticles(last.added), (last.added % 10 == 1 && last.added % 100 != 11 ? "Собрана " : "Собраны ") + time)
        } else {
            (title, detail) = (!sites.isEmpty && sites.allSatisfy { $0.trouble != nil } ? "Сайты не открылись" : "Нового нет", "Проверено \(time)")
        }
    }

    func collect() {
        guard let key, !running, !elsewhere else { return }
        vpn = vpnIsOn()
        (running, note, title, detail) = (true, nil, "Собираю", "Спрашиваю у платформы, что нового нужно")
        let activity = ProcessInfo.processInfo.beginActivity(options: .userInitiated, reason: "Сбор статей")
        work = Task {
            defer { ProcessInfo.processInfo.endActivity(activity) }
            var answer: Note?
            do {
                let outcome = try await Collector.run(key: key, manual: true) { step in Task { @MainActor in self.move(step) } }
                if case .notNow(let reason, let next) = outcome {
                    answer = Note(text: reason + (moment(next).map { ". Снова можно \(when($0))" } ?? ""), calm: true)
                }
            } catch is CancellationError {
            } catch { answer = Note(text: error.localizedDescription) }
            (running, current) = (false, nil)
            if serviceAfterWork { serviceAfterWork = false; turnAuto(true) }
            await refresh()
            note = note ?? answer
        }
    }

    func stop() async {
        work?.cancel()
        await work?.value
    }

    private func move(_ step: Step) {
        guard running else { return }
        switch step {
        case .planned(let feeds):
            for (host, its) in Dictionary(grouping: feeds, by: \.host) { change(host, its.count) { $0.feeds = its.count; $0.added = 0; $0.trouble = nil; $0.passed = 0 } }
        case .opening(let feed): (current, detail) = (feed.host, feed.name)
        case .article(let feed, let number, let total): detail = "\(feed.name), статья \(number) из \(total)"
        case .brought(let feed, let article):
            change(feed.host) { $0.added += 1 }
            withAnimation(NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? nil : .easeOut(duration: 0.25)) { articles.insert(article, at: 0) }
        case .closed(let feed, let trouble): change(feed.host) { $0.passed = ($0.passed ?? 0) + 1; $0.trouble = trouble ?? $0.trouble }
        }
    }

    private func change(_ host: String, _ feeds: Int = 1, _ edit: (inout Site) -> Void) {
        if !sites.contains(where: { $0.host == host }) { sites.append(Site(host: host, feeds: feeds)) }
        if let at = sites.firstIndex(where: { $0.host == host }) { edit(&sites[at]) }
    }

    /// Ключ из буфера или из поля. Не похож на ключ: false, и прежний остаётся. Первый сбор идёт сразу и на глазах, а служба
    /// включается после него: иначе она начала бы его сама и молча.
    func accept(_ text: String, auto wanted: Bool) -> Bool {
        let fresh = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard Key.looksRight(fresh), Key.save(fresh) else { return false }
        key = fresh
        Task {
            await refresh()
            if wanted, vpn, note == nil, articles.isEmpty { serviceAfterWork = true; collect() } else { turnAuto(wanted) }
        }
        return true
    }

    func forget() {
        Key.forget()
        (key, sites, articles, note) = (nil, [], [], nil)
    }

    func turnAuto(_ on: Bool) {
        do { try AutoStart.turn(on: on) } catch { note = Note(text: "Автосбор не переключился: \(error.localizedDescription)") }
        auto = AutoStart.isOn
    }

    /// Когда программа пойдёт сама: служба зовёт её каждый час в одну и ту же минуту.
    var nextAuto: String {
        guard auto else { return "сейчас только по кнопке" }
        guard let nextAt, let run = Calendar.current.nextDate(after: nextAt, matching: DateComponents(minute: AutoStart.minute), matchingPolicy: .nextTime)
        else { return "включён" }
        return "следующий раз \(when(run))"
    }

    /// Статьи по дням, когда их принесли.
    var days: [(day: Date, articles: [Article])] {
        Dictionary(grouping: articles) { Calendar.current.startOfDay(for: moment($0.collected_at) ?? .distantPast) }
            .sorted { $0.key > $1.key }.map { ($0.key, $0.value) }
    }
}

// --- слова ---

private let russian = Locale(identifier: "ru_RU")

func plural(_ count: Int, _ one: String, _ few: String, _ many: String) -> String {
    let tail = count % 100
    if (11...14).contains(tail) { return "\(count) \(many)" }
    return "\(count) \(count % 10 == 1 ? one : (2...4).contains(count % 10) ? few : many)"
}

func newArticles(_ count: Int) -> String { plural(count, "новая статья", "новые статьи", "новых статей") }

/// «сегодня», «вчера», «30 декабря», а прошлогоднее с годом.
func day(_ date: Date) -> String {
    let calendar = Calendar.current
    if calendar.isDateInToday(date) { return "сегодня" }
    if calendar.isDateInYesterday(date) { return "вчера" }
    if calendar.isDateInTomorrow(date) { return "завтра" }
    let old = abs(date.timeIntervalSinceNow) > 300 * 86400
    return date.formatted(old ? .dateTime.day().month(.wide).year().locale(russian) : .dateTime.day().month(.wide).locale(russian))
}

func when(_ date: Date?) -> String {
    guard let date else { return "неизвестно когда" }
    return "\(day(date)) в \(date.formatted(.dateTime.hour().minute().locale(russian)))"
}
