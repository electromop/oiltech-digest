// Проход сбора: спросить у платформы, пора ли и какие ленты открыть, скачать страницы и отдать их ей.
// Программа ничего не разбирает и ничего не решает: что нового на ленте и что положить в базу, знает платформа.

import Foundation

struct Feed: Decodable { let id: Int; let name: String; let host: String; let url: String }

struct Plan: Decodable {
    let due: Bool
    let reason: String?
    let next_at: String?
    let pass_id: Int?
    let user_agent: String?
    let pause_seconds: Double?
    let sources: [Feed]
}

struct Wanted: Decodable { let url: String; let fetch: String }
struct ListingAnswer: Decodable { let articles: [Wanted]; let stop: Bool; let trouble: String? }
struct ArticleAnswer: Decodable { let article: Article?; let stop: Bool }

/// Принесённая статья. `state`: feed (в ленте), waiting (платформа ещё не решила), out (в ленту не попала).
struct Article: Decodable, Identifiable {
    let title: String
    let url: String
    let source: String
    let published_at: String?
    let collected_at: String
    let state: String
    var id: String { url }
}

/// Сайт целиком: лент на нём бывает много, а открывается и отказывает он весь. `trouble`: что не так, словами платформы.
struct SiteState: Decodable { let host: String; let feeds: Int; let added: Int; let trouble: String?; let seen: Bool }

struct PassResult: Decodable { let added: Int; let feeds: Int; let failed: Int }
/// `running`: сбор ещё идёт, его мог начать и автозапуск.
struct LastPass: Decodable { let started_at: String; let running: Bool; let added: Int }

struct Status: Decodable {
    let paused: Bool
    let next_at: String?
    let last: LastPass?
    let sites: [SiteState]
    let articles: [Article]
}

/// Отказ платформы словами: их и видит человек.
struct PlatformError: LocalizedError {
    let text: String
    var errorDescription: String? { text }
}

/// Что ответил сайт. Кода нет: ответа не было (VPN выключен, нет сети).
struct Page {
    var status: Int?
    var finalURL: String?
    var body: Data?
}

/// Платформа: запросы по ключу.
struct Platform {
    static let address = Trial.value("PLATFORM") ?? "https://oiltech-digest.ru"

    let key: String
    private let session: URLSession = {
        let settings = URLSessionConfiguration.ephemeral
        settings.timeoutIntervalForRequest = 60
        return URLSession(configuration: settings)
    }()

    init(key: String) { self.key = key }

    func plan(manual: Bool) async throws -> Plan { try await send("plan", ["manual": manual]) }
    func finish(_ pass: Int) async throws -> PassResult { try await send("finish", ["pass_id": pass]) }
    func status() async throws -> Status { try await send("status", nil) }

    func listing(_ pass: Int, _ feed: Int, _ page: Page) async throws -> ListingAnswer {
        try await send("listing", fields(pass, feed, page))
    }

    func article(_ pass: Int, _ feed: Int, _ url: String, _ page: Page) async throws -> ArticleAnswer {
        try await send("article", fields(pass, feed, page).merging(["url": url]) { $1 })
    }

    private func fields(_ pass: Int, _ feed: Int, _ page: Page) -> [String: Any] {
        var fields: [String: Any] = ["pass_id": pass, "source_id": feed]
        fields["status"] = page.status
        fields["final_url"] = page.finalURL
        fields["body_b64"] = page.body?.base64EncodedString()
        return fields
    }

    private func send<Answer: Decodable>(_ path: String, _ fields: [String: Any]?) async throws -> Answer {
        guard let url = URL(string: "\(Self.address)/api/mac-collector/\(path)") else {
            throw PlatformError(text: "Неверный адрес платформы")
        }
        var request = URLRequest(url: url)
        request.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        request.setValue(appVersion, forHTTPHeaderField: "X-App-Version")
        if let fields {
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: fields)
        }
        let data: Data, response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch let error as URLError {
            if error.code == .cancelled { throw CancellationError() }
            throw PlatformError(text: "Платформа не отвечает. Проверьте интернет")
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard code == 200 else {
            let detail = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"] as? String
            throw PlatformError(text: detail ?? "Платформа ответила кодом \(code)")
        }
        return try JSONDecoder().decode(Answer.self, from: data)
    }
}

/// Сайт: обычный запрос под своим именем, без кук и без попыток обойти отказ.
final class Site: NSObject, URLSessionTaskDelegate {
    static let maxPage = 1_400_000

    private var session: URLSession!
    private let pause: TimeInterval
    private var lastRequest: [String: Date] = [:]

    init(userAgent: String, pause: TimeInterval) {
        self.pause = pause
        super.init()
        let settings = URLSessionConfiguration.ephemeral
        settings.httpAdditionalHeaders = ["User-Agent": userAgent, "Accept": "text/html,application/json;q=0.9,*/*;q=0.5",
                                          "Accept-Language": "en,ru;q=0.8"]
        settings.timeoutIntervalForRequest = 25
        settings.timeoutIntervalForResource = 45
        settings.httpCookieAcceptPolicy = .never
        settings.httpShouldSetCookies = false
        session = URLSession(configuration: settings, delegate: self, delegateQueue: nil)
    }

    func open(_ address: String) async throws -> Page {
        guard let url = URL(string: address), Self.allowed(url), let host = url.host else { return Page() }
        // Между страницами одного сайта пауза: сбор не должен быть ему заметен.
        if let last = lastRequest[host] {
            let wait = pause - Date().timeIntervalSince(last)
            if wait > 0 { try await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000)) }
        }
        defer { lastRequest[host] = Date() }
        do {
            let (stream, response) = try await session.bytes(from: url)
            guard let answer = response as? HTTPURLResponse else { return Page() }
            var body = Data()
            for try await byte in stream {
                body.append(byte)
                // Читаем не дальше предела: бесконечный или сильно сжатый ответ иначе занял бы всю память.
                if body.count > Self.maxPage { stream.task.cancel(); return Page(status: answer.statusCode, finalURL: nil, body: nil) }
            }
            // Без VPN часть сайтов отказывает сразу. О самом сайте это ничего не говорит: считаем, что он не ответил, и платформа
            // попросит его снова через час, а не завтра.
            if [401, 403, 407, 429, 451].contains(answer.statusCode), !vpnIsOn() { return Page() }
            return Page(status: answer.statusCode, finalURL: answer.url?.absoluteString, body: body)
        } catch {
            if Task.isCancelled { throw CancellationError() }
            return Page()
        }
    }

    /// Только https и только имена сайтов: домашнюю сеть программа не открывает.
    static func allowed(_ url: URL) -> Bool {
        guard let host = url.host?.lowercased() else { return false }
        if Trial.on, ["127.0.0.1", "localhost"].contains(host) { return true }
        let numeric = host.contains(":") || host.allSatisfy { $0.isNumber || $0 == "." }
        return url.scheme == "https" && host.contains(".") && !numeric && !host.hasSuffix(".local")
    }

    /// Переадресация только в пределах сайта: куда идти дальше, решает не он.
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest) async -> URLRequest? {
        guard let next = request.url, Self.allowed(next), Self.site(next) == task.originalRequest?.url.map(Self.site) else { return nil }
        return request
    }

    private static func site(_ url: URL) -> String {
        let host = url.host?.lowercased() ?? ""
        return host.hasPrefix("www.") ? String(host.dropFirst(4)) : host
    }
}

/// Ход прохода для окна.
enum Step {
    case planned([Feed])
    case opening(Feed)
    case article(Feed, Int, Int)
    case brought(Feed, Article)
    case closed(Feed, String?)
}

enum Outcome {
    case notNow(String, String?)
    case done(PassResult)
}

enum Collector {
    static func run(key: String, manual: Bool, step: @escaping @Sendable (Step) -> Void = { _ in }) async throws -> Outcome {
        let platform = Platform(key: key)
        // Отдельной задачей: остановили в эту секунду, а проход платформа уже завела, и закрыть его без номера было бы нечем.
        let plan = try await Task.detached { try await platform.plan(manual: manual) }.value
        guard plan.due, let pass = plan.pass_id else { return .notNow(plan.reason ?? "Сейчас собирать нечего", plan.next_at) }
        step(.planned(plan.sources))
        let site = Site(userAgent: plan.user_agent ?? "OilTechDigest/1.0", pause: plan.pause_seconds ?? 2)
        do {
            var refused: Set<String> = []
            for feed in plan.sources where !refused.contains(feed.host) {
                try Task.checkCancellation()
                step(.opening(feed))
                let answer = try await platform.listing(pass, feed.id, try await site.open(feed.url))
                var stop = answer.stop
                for (number, wanted) in answer.articles.enumerated() where !stop {
                    step(.article(feed, number + 1, answer.articles.count))
                    let taken = try await platform.article(pass, feed.id, wanted.url, try await site.open(wanted.fetch))
                    if let article = taken.article { step(.brought(feed, article)) }
                    stop = taken.stop
                }
                step(.closed(feed, answer.trouble))
                // Сайт отказал или замолчал: остальные его ленты в этот раз не открываем.
                if stop { refused.insert(feed.host) }
            }
        } catch {
            // Остановили кнопкой или пропала платформа: проход закрываем, чтобы следующий не ждал, пока его сочтут оборванным.
            _ = try? await Task.detached { try await platform.finish(pass) }.value
            throw error
        }
        return .done(try await platform.finish(pass))
    }
}
