#!/bin/sh
# Сборка программы «Добор новостей» для Mac. Нужны только инструменты командной строки Xcode.
#   sh build.sh <папка>         собрать и положить программу в папку, например /Applications
#   sh build.sh <папка> trial   пробная сборка: платформу, ключ и VPN берёт из окружения (для check.py), к связке ключей и
#                               автозапуску не прикасается
set -eu
target="${1:?укажите папку, например /Applications}"
trial=""
[ "${2:-}" = trial ] && trial="-D TRIAL"
here="$(cd "$(dirname "$0")" && pwd)"
# Во временной папке: в папках iCloud система вешает на файлы метки, с которыми программу не подписать.
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
app="$work/Добор новостей.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"

# Системный набор (SDK) бывает новее компилятора, и тогда сборка не идёт: берём самый свежий, который он понимает.
sdk=""
for one in "$(xcrun --show-sdk-path)" $(ls -d /Library/Developer/CommandLineTools/SDKs/MacOSX[0-9]*.sdk 2>/dev/null | sort -rV); do
  if echo 'import SwiftUI' | swiftc -typecheck -sdk "$one" - 2>/dev/null; then sdk="$one"; break; fi
done
[ -n "$sdk" ] || { echo "Нет подходящего SDK: обновите инструменты командной строки Xcode" >&2; exit 1; }

swiftc -O $trial -swift-version 5 -sdk "$sdk" -target "$(uname -m)-apple-macos13.0" "$here"/Sources/*.swift -o "$app/Contents/MacOS/collector"
cat "$here/Info.plist" > "$app/Contents/Info.plist"
cat "$here/AppIcon.icns" > "$app/Contents/Resources/AppIcon.icns"
# Подпись своя, без учётной записи разработчика: по ней связка ключей узнаёт программу. Защищённый режим (runtime) не даёт чужой
# библиотеке загрузиться внутрь и прочитать ключ.
codesign --force --options runtime --sign - "$app" 2>/dev/null
codesign --verify "$app"
mkdir -p "$target"
rm -rf "$target/Добор новостей.app"
ditto "$app" "$target/Добор новостей.app"
echo "$target/Добор новостей.app"
