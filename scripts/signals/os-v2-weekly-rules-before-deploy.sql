-- ОС v2, недельный список правил агентов: схема ДО выката кода ядра, который её читает.
--
-- Только добавления, повторный прогон безопасен (IF NOT EXISTS). Колонка details у срезов с постоянным значением по
-- умолчанию ложится без переписывания таблицы (срезов единицы). lock_timeout: если замок держит долгий запрос, шаг
-- откажет через 5 с, ничего не изменив: повторить позже. Окно: не во время радара (00:00-02:30 МСК) и не в понедельник
-- 09:00-11:00 (недельный срез).
--
--   ssh <РФ-ядро> 'docker exec -i oiltech_pg psql -U oiltech -d oiltech_digest -X -v ON_ERROR_STOP=1' \
--     < scripts/signals/os-v2-weekly-rules-before-deploy.sql
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE TABLE IF NOT EXISTS signal_markups (
  signal_id       BIGINT PRIMARY KEY REFERENCES signals(id) ON DELETE CASCADE,
  wanted_event_id BIGINT NOT NULL,
  done_event_id   BIGINT,
  attempts        INTEGER NOT NULL DEFAULT 0,
  errors          JSONB NOT NULL DEFAULT '[]'::jsonb,
  refused         JSONB NOT NULL DEFAULT '[]'::jsonb,
  event_ids       BIGINT[] NOT NULL DEFAULT '{}',
  reaction_ids    BIGINT[] NOT NULL DEFAULT '{}',
  model           TEXT,
  prompt_version  TEXT,
  job_id          BIGINT,
  marked_at       TIMESTAMPTZ,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_signal_markups_marked ON signal_markups(marked_at);
CREATE TABLE IF NOT EXISTS rejected_rule_meanings (
  id                    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  agent                 TEXT NOT NULL,
  step                  TEXT NOT NULL,
  category              TEXT,
  topic                 TEXT,
  text                  TEXT NOT NULL,
  rule_kind             TEXT,
  replaces              BIGINT[] NOT NULL DEFAULT '{}',
  event_ids             BIGINT[] NOT NULL DEFAULT '{}',
  signal_ids            BIGINT[] NOT NULL DEFAULT '{}',
  quote                 TEXT,
  proposal_id           BIGINT REFERENCES feedback_actions(id) ON DELETE SET NULL,
  author                TEXT,
  user_id               BIGINT REFERENCES users(id) ON DELETE SET NULL,
  created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
  returned_at           TIMESTAMPTZ,
  returned_by           TEXT,
  returned_proposal_id  BIGINT REFERENCES feedback_actions(id) ON DELETE SET NULL
);
ALTER TABLE feedback_slices ADD COLUMN IF NOT EXISTS details JSONB NOT NULL DEFAULT '{}'::jsonb;
COMMIT;
