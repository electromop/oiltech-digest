// Вид окна: цвета и формы платформы. Значения те же, что у ролей в frontend/src/styles/tokens.css и theme-dark.css.

import SwiftUI

extension Color {
    private static func pair(_ light: Int, _ dark: Int) -> Color {
        Color(nsColor: NSColor(name: nil) { look in
            let hex = look.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? dark : light
            return NSColor(srgbRed: CGFloat(hex >> 16 & 255) / 255, green: CGFloat(hex >> 8 & 255) / 255, blue: CGFloat(hex & 255) / 255, alpha: 1)
        })
    }

    static let shell = pair(0x042746, 0x0B1A2B)
    static let shellText = pair(0xEEF3F8, 0xEEF3F8)
    static let shellQuiet = pair(0xC9D6E5, 0xB5C3D4)
    static let shellBad = pair(0xFFB3BA, 0xFFB3BA)
    static let shellWarn = pair(0xF4C947, 0xF3D392)

    static let layer = pair(0xFFFFFF, 0x18222E)
    static let band = pair(0xF3F6FA, 0x1F2B38)
    static let hover = pair(0xE9EDF3, 0x22303F)
    static let line = pair(0xD9E3F3, 0x2F3E50)
    static let text = pair(0x1A2532, 0xEEF3F8)
    static let quiet = pair(0x46515F, 0xC9D6E5)
    static let helper = pair(0x5C6776, 0xA7B4C3)
    static let link = pair(0x003DA6, 0x8FB2EE)
    static let bad = pair(0x89142A, 0xFFB3BA)

    static let warnText = pair(0x654B07, 0xF3D392)
    static let warnBand = pair(0xFDF1D7, 0x3A2E10)
    static let infoText = pair(0x003DA6, 0xA9C4F2)
    static let infoBand = pair(0xE6EEFA, 0x1C2C47)
    /// Оранжевый платформы значит одно: «сейчас здесь».
    static let now = pair(0xE83D08, 0xFF7A3D)
}

/// Одно поле слева и справа у всего окна: по нему стоят заголовок, сайты, статьи и нижняя строка.
let edge: CGFloat = 24

/// Кнопка в шапке. Прямая, как кнопки платформы, и видна, даже когда окно не впереди.
struct ShellButton: ButtonStyle {
    var outline = false
    @State private var over = false
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        let fill = configuration.isPressed ? 0.78 : over ? 0.9 : 1
        configuration.label
            .font(.system(size: 15, weight: .semibold))
            .foregroundStyle(outline ? Color.shellText : Color(red: 0.016, green: 0.153, blue: 0.275))
            .frame(width: 176, height: 44)
            .background(Color.white.opacity(outline ? (over ? 0.14 : 0) : fill))
            .overlay(Rectangle().strokeBorder(Color.shellQuiet, lineWidth: outline ? 1 : 0))
            .opacity(enabled ? 1 : 0.5)
            .contentShape(Rectangle())
            .onHover { over = $0 && enabled }
    }
}

/// Кнопка на светлом: синяя заливка или контур.
struct PageButton: ButtonStyle {
    var main = false
    @State private var over = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(main ? Color.white : Color.link)
            .frame(width: 96, height: 32)
            .background(main ? Color(red: 0, green: 0.24, blue: 0.65).opacity(configuration.isPressed ? 0.8 : over ? 0.9 : 1)
                             : Color.hover.opacity(over || configuration.isPressed ? 1 : 0))
            .overlay(Rectangle().strokeBorder(Color.link, lineWidth: main ? 0 : 1))
            .contentShape(Rectangle())
            .onHover { over = $0 }
    }
}

/// Строка списка, которая вся нажимается.
struct RowButton: ButtonStyle {
    @State private var over = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(over || configuration.isPressed ? Color.hover : Color.layer)
            .contentShape(Rectangle())
            .onHover { over = $0 }
    }
}
