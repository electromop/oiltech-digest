-- Кабинет в Telegram, ступень 2 (бот в группе и канал сигналов). Выполнить на живой базе ДО выката кода ядра: новый
-- код читает эти таблицы и колонку при каждом цикле бота и в «Профиле». Старые данные не меняются. Блок совпадает с
-- концом db/schema.sql (тест tests/test_cabinet_step2_schema.py).
-- Откат после отката кода: DROP TABLE channel_posts, bot_messages, bot_outbox; ALTER TABLE users DROP COLUMN timezone;
-- >>> кабинет, ступень 2
-- Часовой пояс учётки (его шлёт кабинет с устройства): по нему бот молчит с 22:00 до 08:00.
ALTER TABLE users ADD COLUMN IF NOT EXISTS timezone TEXT NOT NULL DEFAULT 'Europe/Moscow';
-- Очередь сообщений бота: сводка недели в группы и уведомления людям (итог по материалу, вышел выпуск). Бот на внешнем
-- узле забирает её сам: строка берётся на время (claimed_until), отправленная закрывается итогом. Повтор не ставится
-- дважды (dedupe_key). Личное сообщение несёт учётку адресата, его номер Telegram берётся при выдаче; not_before: тихие
-- часы адресата; expires_at: позже не отправлять.
CREATE TABLE IF NOT EXISTS bot_outbox (
  id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind           TEXT NOT NULL,
  dedupe_key     TEXT NOT NULL UNIQUE,
  user_id        BIGINT REFERENCES users(id) ON DELETE CASCADE,
  payload        JSONB NOT NULL DEFAULT '{}'::jsonb,
  not_before     TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at     TIMESTAMPTZ,
  status         TEXT NOT NULL DEFAULT 'pending',
  attempts       INTEGER NOT NULL DEFAULT 0,
  claimed_until  TIMESTAMPTZ,
  result         JSONB,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  done_at        TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_bot_outbox_due ON bot_outbox (status, not_before);
-- Публичные сообщения бота в группах (сводка недели, итоговая карточка материала): реакции на них идут в «Интерес».
CREATE TABLE IF NOT EXISTS bot_messages (
  chat_id     BIGINT NOT NULL,
  message_id  BIGINT NOT NULL,
  kind        TEXT NOT NULL,
  ref         TEXT,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (chat_id, message_id)
);
-- Посты канала сигналов: один на сигнал (каждый уходит один раз). version: отпечаток открытых полей поста, правка
-- карточки его меняет, и бот правит пост; снятие с платформы убирает пост (removed). Публикация берётся на время
-- (claimed_until), упавшая повторяется до трёх раз. reactions: сколько реакций было у поста (события интереса по
-- приросту).
CREATE TABLE IF NOT EXISTS channel_posts (
  signal_id      BIGINT PRIMARY KEY REFERENCES signals(id) ON DELETE CASCADE,
  chat_id        BIGINT,
  message_id     BIGINT,
  version        TEXT,
  status         TEXT NOT NULL DEFAULT 'pending',
  attempts       INTEGER NOT NULL DEFAULT 0,
  claimed_until  TIMESTAMPTZ,
  reactions      INTEGER NOT NULL DEFAULT 0,
  posted_at      TIMESTAMPTZ,
  edited_at      TIMESTAMPTZ,
  removed_at     TIMESTAMPTZ,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_channel_posts_message ON channel_posts (chat_id, message_id)
  WHERE message_id IS NOT NULL;
-- <<< кабинет, ступень 2
