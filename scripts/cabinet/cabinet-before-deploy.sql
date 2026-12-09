-- Кабинет в Telegram, ступень 1. Выполнить на живой базе ДО выката кода ядра: новый код читает эти таблицы и колонки
-- при каждом входе (вид сессии), на витрине («Не оценено мной»), в материалах и в «Статистике». Старые данные не
-- меняются; колонки получают значения по умолчанию, у материалов из бота ничего не переписывается. Блок совпадает с
-- концом db/schema.sql (тест tests/test_cabinet_schema.py).
-- Откат после отката кода: DROP TABLE interest_events, download_links, telegram_login_attempts, telegram_link_codes,
-- telegram_links;
-- ALTER TABLE users DROP COLUMN display_name, DROP COLUMN society_id, DROP COLUMN theme; DROP TABLE societies;
-- ALTER TABLE user_sessions DROP COLUMN kind; колонки user_id, origin, client_key у colleague_materials оставить.

-- >>> кабинет, ступень 1
-- Общества: список ведёт администратор, человек выбирает своё в настройках учётки.
CREATE TABLE IF NOT EXISTS societies (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE,
  created_by  BIGINT REFERENCES users(id) ON DELETE SET NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Учётка: необязательное имя (без него автор показан почтой), общество, тема интерфейса.
ALTER TABLE users ADD COLUMN IF NOT EXISTS display_name TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS society_id BIGINT REFERENCES societies(id) ON DELETE SET NULL;
ALTER TABLE users ADD COLUMN IF NOT EXISTS theme TEXT NOT NULL DEFAULT 'system'
  CHECK (theme IN ('system', 'light', 'dark'));
-- Вид сессии: site (кука сайта, 30 дней) или cabinet (токен кабинета в заголовке, 12 часов).
ALTER TABLE user_sessions ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'site';
-- Связка номера Telegram с учёткой: один к одному в обе стороны.
CREATE TABLE IF NOT EXISTS telegram_links (
  user_id      BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  tg_user_id   BIGINT NOT NULL UNIQUE,
  tg_username  TEXT,
  linked_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Попытки входа по подписи Telegram: лимит неудач с адреса; строки старше срока удаляет maintenance-cleanup.
CREATE TABLE IF NOT EXISTS telegram_login_attempts (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  client_ip   TEXT,
  tg_user_id  BIGINT,
  outcome     TEXT NOT NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_telegram_login_attempts_ip ON telegram_login_attempts (client_ip, created_at);
CREATE INDEX IF NOT EXISTS idx_telegram_login_attempts_user ON telegram_login_attempts (tg_user_id, created_at);
-- Одноразовый код связки Telegram: его выдаёт вошедшая сессия платформы («Моё», «Связать Telegram»), в Telegram он
-- приходит в подписанных данных запуска или вводится руками. Один действующий код на учётку, в базе отпечаток.
CREATE TABLE IF NOT EXISTS telegram_link_codes (
  user_id     BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  code_hash   TEXT NOT NULL UNIQUE,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at  TIMESTAMPTZ NOT NULL
);
-- Материалы: учётка автора (материал из кабинета и материал связанного номера Telegram), откуда пришёл (bot, cabinet),
-- ключ формы кабинета от повторной отправки. У материала из кабинета нет сообщения Telegram.
ALTER TABLE colleague_materials ADD COLUMN IF NOT EXISTS user_id BIGINT REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE colleague_materials ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'bot';
ALTER TABLE colleague_materials ADD COLUMN IF NOT EXISTS client_key TEXT;
ALTER TABLE colleague_materials ALTER COLUMN tg_chat_id DROP NOT NULL;
ALTER TABLE colleague_materials ALTER COLUMN tg_message_id DROP NOT NULL;
ALTER TABLE colleague_materials ALTER COLUMN tg_user_id DROP NOT NULL;
CREATE INDEX IF NOT EXISTS idx_colleague_materials_user ON colleague_materials (user_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_colleague_materials_client_key
  ON colleague_materials (user_id, client_key) WHERE client_key IS NOT NULL;
-- Одноразовые ссылки скачивания: отпечаток ссылки, чья она, что отдаёт (вид и ссылка на файл), срок и когда отдана.
CREATE TABLE IF NOT EXISTS download_links (
  token_hash  TEXT PRIMARY KEY,
  user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind        TEXT NOT NULL,
  ref         TEXT NOT NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at  TIMESTAMPTZ NOT NULL,
  used_at     TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_download_links_user ON download_links (user_id, created_at);
-- События интереса: учётка (у реакции в группе без связки пусто, тогда номер Telegram), вид действия, место (cabinet,
-- site, bot), сигнал, время. Хранятся 12 месяцев (maintenance-cleanup).
CREATE TABLE IF NOT EXISTS interest_events (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     BIGINT REFERENCES users(id) ON DELETE CASCADE,
  tg_user_id  BIGINT,
  kind        TEXT NOT NULL,
  place       TEXT NOT NULL,
  signal_id   BIGINT,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_interest_events_created ON interest_events (created_at);
CREATE INDEX IF NOT EXISTS idx_interest_events_user ON interest_events (user_id, created_at);
-- <<< кабинет, ступень 1
