-- Колокольчик с уведомлениями: строки людей и память шага планировщика. Выполнить на живой базе ДО выката кода ядра: новый
-- код читает эти таблицы в каждом цикле и при каждом запросе списка. Старые данные не меняются, повтор ничего не меняет.
-- Блок совпадает с концом db/schema.sql (тест tests/test_notifications_schema.py).
-- Откат после отката кода: DROP TABLE notifications, notification_memory;
-- >>> уведомления
-- Колокольчик: строка на человека и событие. kind: close (скоро закроется выпуск), decide (предложения правил скоро
-- устареют), issue (вышел выпуск), material (решение по материалу), sources (неполадки источников); subject: предмет, у
-- материала его номер: в списке видна последняя строка вида, у материалов последняя по каждому; event_key: второй раз той
-- же учётке событие не заводится; event_at: плановый момент события; due_at: плановый срок дела; data: данные для текста;
-- seen_at, removed_at: человек посмотрел и убрал. Горит ли дело, решается при чтении, здесь этого нет.
CREATE TABLE IF NOT EXISTS notifications (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind        TEXT NOT NULL,
  subject     TEXT NOT NULL DEFAULT '',
  event_key   TEXT NOT NULL,
  event_at    TIMESTAMPTZ NOT NULL,
  due_at      TIMESTAMPTZ,
  data        JSONB NOT NULL DEFAULT '{}'::jsonb,
  seen_at     TIMESTAMPTZ,
  removed_at  TIMESTAMPTZ,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (user_id, event_key)
);
CREATE INDEX IF NOT EXISTS idx_notifications_latest ON notifications (user_id, kind, subject, event_at DESC);
-- Что шаг планировщика уже видел; строки людей чистятся по сроку, а это остаётся. kind и subject: заведённое событие
-- (event, его ключ), последний итог «Отбора» по материалу (material, номер), поломка источника, о которой сообщили
-- (source, номер), запуск, для которого запомнены прежние итоги (launch).
CREATE TABLE IF NOT EXISTS notification_memory (
  kind      TEXT NOT NULL,
  subject   TEXT NOT NULL,
  state     TEXT NOT NULL,
  noted_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (kind, subject)
);
-- <<< уведомления
