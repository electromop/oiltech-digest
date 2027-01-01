-- Сбор с Mac. Выполнить на живой базе ДО выката кода ядра, без init-db: новый код читает эти таблицы в шаге source-watch и
-- на экране «Источники». Только новые таблицы и их индексы, прочие не трогаются. Тот же текст в oiltech_digest/db/schema.sql.
-- Откат (только после отката кода): DROP TABLE IF EXISTS mac_collector_feeds, mac_collector_passes, mac_collector_keys;
-- Сбор с Mac (mac_collector.py): сайты, которые отказывают сетям хостинга, открывает программа на компьютере администратора
-- и приносит страницы ядру. Действует один ключ, он хранится хэшем, прежние отозваны.
CREATE TABLE IF NOT EXISTS mac_collector_keys (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  key_hash      TEXT NOT NULL UNIQUE,          -- SHA-256 в hex; сам ключ показан один раз
  issued_by     BIGINT REFERENCES users(id) ON DELETE SET NULL,
  issued_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  revoked_at    TIMESTAMPTZ,
  paused_at     TIMESTAMPTZ,                   -- «Выключить»: ключ цел, проходов нет
  last_seen_at  TIMESTAMPTZ,
  app_version   TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_mac_collector_keys_live ON mac_collector_keys ((TRUE)) WHERE revoked_at IS NULL;
CREATE TABLE IF NOT EXISTS mac_collector_passes (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  key_id        BIGINT NOT NULL REFERENCES mac_collector_keys(id) ON DELETE CASCADE,
  manual        BOOLEAN NOT NULL DEFAULT FALSE,
  started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  touched_at    TIMESTAMPTZ NOT NULL DEFAULT now(),  -- последний запрос прохода: замолчал, значит оборван
  misses        INTEGER NOT NULL DEFAULT 0,    -- отказов сайта подряд
  finished_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_mac_collector_passes_started ON mac_collector_passes(started_at DESC);
CREATE TABLE IF NOT EXISTS mac_collector_feeds (
  pass_id       BIGINT NOT NULL REFERENCES mac_collector_passes(id) ON DELETE CASCADE,
  source_id     BIGINT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
  checked_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  listing       TEXT NOT NULL,                 -- ok; refused: сайт отказал; no_answer; http_error; unreadable; empty
  status        INTEGER,                       -- код ответа ленты
  candidates    INTEGER NOT NULL DEFAULT 0,
  known         INTEGER NOT NULL DEFAULT 0,
  added         INTEGER NOT NULL DEFAULT 0,
  skipped       INTEGER NOT NULL DEFAULT 0,    -- старые, повторы и отсев предфильтра
  failed        INTEGER NOT NULL DEFAULT 0,    -- страница статьи не открылась или без текста
  pending       JSONB NOT NULL DEFAULT '{}'::jsonb,  -- статьи, которых ещё нет: адрес, карточка, asked: ждём, tries: неудач
  PRIMARY KEY (pass_id, source_id)
);
CREATE INDEX IF NOT EXISTS idx_mac_collector_feeds_source ON mac_collector_feeds(source_id, checked_at DESC);
