-- Сторож вёрстки источников. Выполнить на живой базе ДО выката кода ядра, без init-db: новый код пишет эту таблицу в
-- шаге source-watch и читает её в отчёте здоровья источников (экран «Источники», без неё 500). Только новая таблица и
-- её индексы, прочие таблицы не трогаются. Тот же текст в oiltech_digest/db/schema.sql.
-- Откат (только после отката кода): DROP TABLE IF EXISTS source_watch_checks;
CREATE TABLE IF NOT EXISTS source_watch_checks (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_id   BIGINT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
  checked_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  verdict     TEXT NOT NULL,
  reason      TEXT NOT NULL DEFAULT '',
  path        TEXT NOT NULL DEFAULT '',
  details     JSONB NOT NULL DEFAULT '{}'::jsonb,
  notified    BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS idx_source_watch_checks_source ON source_watch_checks(source_id, checked_at DESC);
CREATE INDEX IF NOT EXISTS idx_source_watch_checks_checked ON source_watch_checks(checked_at DESC);
