// Окно программы: что принесено и откуда, одна кнопка, ход сбора по сайтам.

import AppKit
import SwiftUI

struct CollectorApp: App {
    @NSApplicationDelegateAdaptor(Delegate.self) private var delegate
    @StateObject private var model = Model.shared

    var body: some Scene {
        Window(appName, id: "main") {
            RootView(model: model)
        }
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentSize)
        .defaultSize(width: 600, height: 720)
        .commands { CommandGroup(replacing: .newItem) {} }
    }
}

final class Delegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) { AutoStart.followTheApp() }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationDidBecomeActive(_ notification: Notification) { Task { await Model.shared.refresh() } }

    /// Закрыли посреди сбора: проход закрывается на платформе, собранное уже у неё.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard Model.shared.running else { return .terminateNow }
        Task { await Model.shared.stop(); NSApp.reply(toApplicationShouldTerminate: true) }
        return .terminateLater
    }
}

struct RootView: View {
    /// Высота строки с кнопками окна: шапка начинается под ними, от самого верха.
    static let bar = NSWindow.frameRect(forContentRect: .zero, styleMask: .titled).height
    @ObservedObject var model: Model

    var body: some View {
        Group { if model.key == nil { KeyView(model: model) } else { MainView(model: model) } }
            .frame(width: 600)
            .background(Color.layer)
            .foregroundStyle(Color.text)
            .tint(.link)
            .padding(.top, -Self.bar)
    }
}

/// Только адреса сайтов: строка из списка не должна открыть файл или чужую программу.
private func open(_ address: String) {
    guard let url = URL(string: address), ["https", "http"].contains(url.scheme) else { return }
    NSWorkspace.shared.open(url)
}

/// Шапка: имя программы вровень с кнопками окна, крупная строка, справа главное действие.
struct Shell<Corner: View, Action: View, Below: View>: View {
    let title: String
    let detail: String
    @ViewBuilder let corner: Corner
    @ViewBuilder let action: Action
    @ViewBuilder let below: Below

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(appName).fontWeight(.semibold).padding(.leading, 56)
                Spacer()
                corner
            }
            .font(.system(size: 12)).foregroundStyle(Color.shellQuiet).frame(height: RootView.bar)
            HStack(spacing: 20) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(title).font(.system(size: 34, weight: .bold)).fontWidth(.condensed).lineLimit(1).fixedSize()
                        .accessibilityAddTraits(.isHeader)
                    Text(detail).font(.system(size: 13)).foregroundStyle(Color.shellQuiet).lineLimit(1).truncationMode(.tail)
                }
                Spacer(minLength: 0)
                action
            }
            .padding(.top, 16).padding(.bottom, 20)
            below
        }
        .padding(.horizontal, edge)
        .foregroundStyle(Color.shellText)
        .background(Color.shell)
    }
}

struct MainView: View {
    @ObservedObject var model: Model

    private var note: Model.Note? {
        model.note ?? (model.vpn || model.running ? nil : .init(text: "Без VPN эти сайты не открываются. Сначала включите его."))
    }

    var body: some View {
        VStack(spacing: 0) {
            Shell(title: model.title, detail: model.detail) {
                Label(model.vpn ? "VPN включён" : "VPN выключен", systemImage: model.vpn ? "checkmark.shield.fill" : "exclamationmark.shield.fill")
                    .foregroundStyle(model.vpn ? Color.shellQuiet : Color.shellWarn)
            } action: {
                if model.running {
                    Button("Остановить") { Task { await model.stop() } }.buttonStyle(ShellButton(outline: true))
                } else {
                    Button(model.elsewhere ? "Идёт сбор" : "Собрать сейчас", action: model.collect)
                        .buttonStyle(ShellButton(outline: model.elsewhere)).keyboardShortcut(.defaultAction).disabled(model.elsewhere)
                }
            } below: {
                if !model.sites.isEmpty { Sites(sites: model.sites, current: model.current) }
            }
            if let note { Band(note: note) }
            Brought(model: model)
            Footer(model: model)
        }
        // Пока статей нет, окно по высоте текста, а не с пустым полем под ним.
        .frame(minHeight: model.articles.isEmpty ? nil : 600, idealHeight: model.articles.isEmpty ? nil : 720,
               maxHeight: model.articles.isEmpty ? nil : .infinity)
        .task { await model.refresh() }
    }
}

/// Сайты в ряд. Черта над сайтом показывает ход сбора (оранжевая там, где программа сейчас), а после него итог: белая, если
/// сайт дал новое, красная, если не открылся.
struct Sites: View {
    let sites: [Model.Site]
    let current: String?

    var body: some View {
        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 16, alignment: .top), count: min(max(sites.count, 1), 3)), spacing: 14) {
            ForEach(sites) { site in
                VStack(alignment: .leading, spacing: 3) {
                    track(site).frame(height: 3).padding(.bottom, 7)
                    Text(site.host).font(.system(size: 12)).foregroundStyle(Color.shellQuiet)
                    Text(result(site)).font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(site.trouble != nil ? Color.shellBad : site.added > 0 || site.host == current ? Color.shellText : Color.shellQuiet)
                }
                .lineLimit(1).minimumScaleFactor(0.8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
            }
        }
        .padding(.bottom, 18)
    }

    private func track(_ site: Model.Site) -> some View {
        let done = site.passed.map { Double($0) / Double(max(site.feeds, 1)) } ?? (site.added > 0 || site.trouble != nil ? 1 : 0)
        return GeometryReader { space in
            ZStack(alignment: .leading) {
                Rectangle().fill(Color.white.opacity(0.24))
                Rectangle().fill(site.trouble != nil ? Color.shellBad : done < 1 ? Color.now : Color.white)
                    .frame(width: space.size.width * (site.host == current ? max(done, 0.06) : done))
            }
        }
        .animation(.easeOut(duration: 0.3), value: done)
    }

    private func result(_ site: Model.Site) -> String {
        if let trouble = site.trouble { return trouble }
        if let passed = site.passed, passed < site.feeds {
            if site.added > 0 { return newArticles(site.added) }
            return site.host == current ? (site.feeds > 1 ? "лента \(passed + 1) из \(site.feeds)" : "открываю") : "ждёт очереди"
        }
        return site.added > 0 ? newArticles(site.added) : site.seen ? "нового нет" : "ещё не открывали"
    }
}

/// Полоса под шапкой: что мешает и что сделать.
struct Band: View {
    let note: Model.Note

    var body: some View {
        Text(note.text).font(.system(size: 13, weight: .medium)).fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, edge).padding(.vertical, 10)
            .foregroundStyle(note.calm ? Color.infoText : Color.warnText)
            .background(note.calm ? Color.infoBand : Color.warnBand)
    }
}

/// Принесённые статьи по дням: заголовок, откуда, когда вышла и что с ней на платформе.
struct Brought: View {
    @ObservedObject var model: Model

    var body: some View {
        if model.articles.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text("Здесь появятся статьи с этих сайтов").font(.system(size: 15, weight: .semibold))
                Text("Нажмите «Собрать сейчас». Программа обойдёт сайты по очереди и передаст новые статьи платформе, а та отберёт в ленту нужные.")
                    .font(.system(size: 13)).foregroundStyle(Color.quiet).fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading).padding(edge)
        } else {
            ScrollView {
                LazyVStack(spacing: 0, pinnedViews: .sectionHeaders) {
                    ForEach(model.days, id: \.day) { group in
                        Section {
                            ForEach(group.articles) { article in ArticleRow(article: article, last: article.id == group.articles.last?.id) }
                        } header: {
                            HStack {
                                Text(day(group.day).prefix(1).uppercased() + day(group.day).dropFirst())
                                Spacer()
                                Text(count(group.articles)).fontWeight(.regular)
                            }
                            .font(.system(size: 12, weight: .semibold)).foregroundStyle(Color.quiet)
                            .padding(.horizontal, edge).frame(height: 30).background(Color.band)
                        }
                    }
                }
            }
        }
    }

    private func count(_ articles: [Article]) -> String {
        let taken = articles.filter { $0.state == "feed" }.count
        let all = taken == articles.count && taken > 1
        return plural(articles.count, "статья", "статьи", "статей") + (taken > 0 ? ", \(all ? "все" : "\(taken)") в ленте" : "")
    }
}

struct ArticleRow: View {
    let article: Article
    let last: Bool

    var body: some View {
        Button { open(article.url) } label: {
            VStack(alignment: .leading, spacing: 5) {
                Text(article.title).font(.system(size: 14, weight: .medium)).lineSpacing(2).lineLimit(2).multilineTextAlignment(.leading)
                HStack(spacing: 0) {
                    Text(article.source).lineLimit(1)
                    Spacer(minLength: 12)
                    Text(moment(article.published_at).map(day) ?? "").frame(width: 120, alignment: .trailing)
                    Text(fate).fontWeight(article.state == "feed" ? .semibold : .regular)
                        .foregroundStyle(article.state == "feed" ? Color.link : Color.helper).frame(width: 78, alignment: .trailing)
                }
                .font(.system(size: 12)).foregroundStyle(Color.helper)
            }
            .padding(.horizontal, edge).padding(.vertical, 11)
            .overlay(alignment: .bottom) { if !last { Rectangle().fill(Color.line).frame(height: 1).padding(.horizontal, edge) } }
        }
        .buttonStyle(RowButton())
        .help("Открыть статью на сайте")
    }

    private var fate: String {
        switch article.state {
        case "feed": return "в ленте"
        case "out": return "не взята"
        default: return "на отборе"
        }
    }
}

struct Footer: View {
    @ObservedObject var model: Model

    var body: some View {
        HStack(spacing: 10) {
            AutoToggle(isOn: Binding(get: { model.auto }, set: model.turnAuto), detail: model.nextAuto)
            Spacer(minLength: 0)
            Button("Открыть ленту") { open(Platform.address) }.buttonStyle(.plain).foregroundStyle(Color.link)
                .font(.system(size: 13, weight: .medium)).onHover { $0 ? NSCursor.pointingHand.push() : NSCursor.pop() }
            Menu {
                Button("Экран «Источники»") { open("\(Platform.address)/?screen=sources") }
                Button("Журнал автосбора") { NSWorkspace.shared.open(Log.file) }.disabled(!FileManager.default.fileExists(atPath: Log.file.path))
                Divider()
                Button("Сменить ключ", action: model.forget).disabled(model.running)
            } label: { Image(systemName: "ellipsis.circle") }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize().padding(.trailing, -4).accessibilityLabel("Ещё")
        }
        .padding(.horizontal, edge).frame(height: 52)
        .overlay(alignment: .top) { Rectangle().fill(Color.line).frame(height: 1) }
    }
}

struct AutoToggle: View {
    @Binding var isOn: Bool
    let detail: String

    var body: some View {
        HStack(spacing: 10) {
            Toggle("Собирать каждый день", isOn: $isOn).toggleStyle(.switch).controlSize(.small).labelsHidden()
            Text("Собирать каждый день").font(.system(size: 13, weight: .medium)).accessibilityHidden(true)
            Text(detail).font(.system(size: 12)).foregroundStyle(Color.helper)
        }
        .lineLimit(1)
    }
}

/// Первый запуск: ключ с платформы. Подошёл, и окно сразу открывает сбор.
struct KeyView: View {
    @ObservedObject var model: Model
    @State private var text = ""
    @State private var wrong = false
    @State private var auto = true

    var body: some View {
        VStack(spacing: 0) {
            Shell(title: "Подключите программу", detail: "Ключ нужен один раз, его выдаёт платформа") {} action: {} below: {}
            VStack(alignment: .leading, spacing: 0) {
                step("1. Откройте на платформе экран «Источники»") {
                    Button("Открыть") { open("\(Platform.address)/?screen=sources") }.buttonStyle(PageButton())
                }
                step("2. В блоке «Сбор с Mac» выдайте ключ и скопируйте его") {}
                step("3. Вернитесь сюда и вставьте ключ") {
                    Button("Вставить") { text = NSPasteboard.general.string(forType: .string) ?? ""; check() }
                        .buttonStyle(PageButton(main: true)).keyboardShortcut(.defaultAction)
                }
                TextField("mac_…", text: $text).textFieldStyle(.plain).font(.system(size: 13).monospaced())
                    .padding(.horizontal, 12).frame(height: 40).background(Color.band)
                    .overlay(alignment: .bottom) { Rectangle().fill(wrong ? Color.bad : Color.helper).frame(height: 1) }
                    .padding(.top, 16)
                    .onChange(of: text) { fresh in if Key.looksRight(fresh.trimmingCharacters(in: .whitespacesAndNewlines)) { check() } else { wrong = false } }
                    .onSubmit(check)
                Text(wrong ? "Это не ключ. Он начинается с mac_, скопируйте его на платформе целиком." : " ")
                    .font(.system(size: 12)).foregroundStyle(Color.bad).padding(.top, 6)
            }
            .padding(.horizontal, edge).padding(.top, 8).padding(.bottom, 14)
            HStack { AutoToggle(isOn: $auto, detail: "при включении Mac, нужен VPN"); Spacer() }
                .padding(.horizontal, edge).frame(height: 52)
                .overlay(alignment: .top) { Rectangle().fill(Color.line).frame(height: 1) }
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    private func step<Control: View>(_ words: String, @ViewBuilder control: () -> Control) -> some View {
        HStack { Text(words).font(.system(size: 14, weight: .medium)); Spacer(minLength: 12); control() }
            .frame(height: 52)
            .overlay(alignment: .bottom) { Rectangle().fill(Color.line).frame(height: 1) }
    }

    private func check() {
        wrong = !model.accept(text, auto: auto)
    }
}
