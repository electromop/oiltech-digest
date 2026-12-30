-- Раздел «Конференции»: мероприятия, их связь с публикациями и отметки «Я собираюсь». Выполнить на живой базе ДО выката
-- кода ядра: новый код читает эти таблицы на экране и в шаге планировщика. Старые данные не меняются, повтор ничего не
-- меняет. Блок совпадает с концом db/schema.sql (тест tests/test_industry_events_schema.py).
-- Откат после отката кода: DROP TABLE industry_event_plans, industry_event_links, industry_events;
-- >>> отраслевые мероприятия
-- Раздел «Конференции»: список ведёт администратор, каждый год одной серии своя запись. Точных дат может не быть
-- (starts_on и ends_on пусты): тогда известен месяц (month, «2027-09») или не объявлено ничего. variants: как мероприятие
-- пишут в публикациях, по ним код ищет связь; linked_at: когда связь посчитана (пусто: ещё ищется).
CREATE TABLE IF NOT EXISTS industry_events (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name          TEXT NOT NULL,
  name_key      TEXT NOT NULL UNIQUE,
  short_name    TEXT NOT NULL,
  series        TEXT NOT NULL,
  starts_on     DATE,
  ends_on       DATE,
  month         TEXT,
  city          TEXT,
  country       TEXT,
  venue         TEXT,
  organizer     TEXT,
  theme         TEXT NOT NULL,
  site_url      TEXT NOT NULL,
  register_url  TEXT,
  note          TEXT,
  checked_on    DATE,
  variants      TEXT[] NOT NULL,
  linked_at     TIMESTAMPTZ,
  created_by    BIGINT REFERENCES users(id) ON DELETE SET NULL,
  updated_by    BIGINT REFERENCES users(id) ON DELETE SET NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK ((starts_on IS NULL) = (ends_on IS NULL)),
  CHECK (starts_on IS NULL OR (starts_on <= ends_on AND month IS NULL))
);
-- Публикации, которые называют мероприятие: статья ленты, находка поиска или карточка рассказа коллеги, у которого своей
-- публикации нет. Считает код (industry_event_links) при правке записи и раз в сутки шагом планировщика; какие из них видны
-- в лентах, экран узнаёт при чтении.
CREATE TABLE IF NOT EXISTS industry_event_links (
  event_id     BIGINT NOT NULL REFERENCES industry_events(id) ON DELETE CASCADE,
  article_id   BIGINT REFERENCES articles(id) ON DELETE CASCADE,
  evidence_id  BIGINT REFERENCES signal_evidence(id) ON DELETE CASCADE,
  signal_id    BIGINT REFERENCES signals(id) ON DELETE CASCADE,
  in_title     BOOLEAN NOT NULL,
  CHECK (num_nonnulls(article_id, evidence_id, signal_id) = 1)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_industry_event_links_article ON industry_event_links (article_id, event_id)
  WHERE article_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_industry_event_links_evidence ON industry_event_links (evidence_id, event_id)
  WHERE evidence_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_industry_event_links_signal ON industry_event_links (signal_id, event_id)
  WHERE signal_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_industry_event_links_event ON industry_event_links (event_id);
-- «Я собираюсь»: раздел «Мои» у каждой учётки свой.
CREATE TABLE IF NOT EXISTS industry_event_plans (
  user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  event_id    BIGINT NOT NULL REFERENCES industry_events(id) ON DELETE CASCADE,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, event_id)
);
CREATE INDEX IF NOT EXISTS idx_industry_event_plans_event ON industry_event_plans (event_id);
-- <<< отраслевые мероприятия
