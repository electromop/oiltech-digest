-- ОС v2, проверка набора правил и сторож решений агента: схема ДО выката кода ядра, который её читает.
--
-- Только добавление, повторный прогон безопасен (IF NOT EXISTS). Новая таблица дней сторожа решений агента (сторож
-- смотрит раз в сутки); проверка набора и тревоги сторожа живут в прежних таблицах (rule_checks, feedback_actions).
-- lock_timeout: если замок держит долгий запрос, шаг откажет через 5 с, ничего не изменив: повторить позже. Окно: не во
-- время радара (00:00-02:30 МСК) и не в понедельник 09:00-11:00 (недельный срез).
--
--   ssh <РФ-ядро> 'docker exec -i oiltech_pg psql -U oiltech -d oiltech_digest -X -v ON_ERROR_STOP=1' \
--     < scripts/signals/os-v2-rule-set-check-before-deploy.sql
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE TABLE IF NOT EXISTS agent_watch_runs (
  day         DATE PRIMARY KEY,
  details     JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMIT;
