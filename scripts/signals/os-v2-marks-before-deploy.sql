-- ОС v2, правки карточки по отметке администратора (#220): схема ДО выката кода ядра, который её читает.
--
-- Только добавления, повторный прогон безопасен (IF NOT EXISTS). Колонка text_fit с постоянным значением по умолчанию
-- ложится без переписывания таблицы. Индекс строится без CONCURRENTLY: строк «сразу» в журнале ОС сотни.
-- lock_timeout: ALTER берёт на signal_feedback_events эксклюзивный замок; если его держит долгий запрос, шаг откажет через
-- 5 с, ничего не изменив: повторить позже. Окно: не во время радара (00:00-02:30 МСК) и не в понедельник 09:00-11:00.
--
--   ssh <РФ-ядро> 'docker exec -i oiltech_pg psql -U oiltech -d oiltech_digest -X -v ON_ERROR_STOP=1' \
--     < scripts/signals/os-v2-marks-before-deploy.sql
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS attributes_json JSONB;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS text_fit BOOLEAN NOT NULL DEFAULT FALSE;
CREATE INDEX IF NOT EXISTS idx_feedback_actions_pending ON feedback_actions(signal_id)
  WHERE kind = 'immediate' AND details ? 'pending';
COMMIT;
