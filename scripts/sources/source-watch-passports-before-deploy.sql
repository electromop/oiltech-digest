-- Второй шаг сторожа вёрстки: паспорт источника (контрольные статьи с эталоном, каркас ленты и статей). Выполнить на
-- живой базе ДО выката кода ядра, без init-db: новый код читает и пишет эту таблицу в шаге source-watch и при выдаче
-- задач сбора воркеру NL (план проверки). Только новая таблица, прочие не трогаются. Тот же текст в
-- oiltech_digest/db/schema.sql.
-- Откат (только после отката кода): DROP TABLE IF EXISTS source_watch_passports;
CREATE TABLE IF NOT EXISTS source_watch_passports (
  source_id          BIGINT PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
  controls           JSONB NOT NULL DEFAULT '[]'::jsonb,
  layout             JSONB NOT NULL DEFAULT '{}'::jsonb,
  extraction_version TEXT NOT NULL DEFAULT '',
  judged             JSONB NOT NULL DEFAULT '{}'::jsonb,
  nl_planned_at      TIMESTAMPTZ,
  updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
