-- OilTech Digest: схема БД (PostgreSQL).
-- Структура и связи: по docs/architecture.md §9. Типы адаптированы под Postgres.
-- Идемпотентно: повторный запуск безопасен (CREATE TABLE IF NOT EXISTS).
-- На Issue #1 наполняются только sources и articles; остальные таблицы создаются «впрок».

-- =========================================================================
-- Источники
-- =========================================================================
CREATE TABLE IF NOT EXISTS sources (
  id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name           TEXT NOT NULL,
  source_type    TEXT NOT NULL,                 -- из Excel «Тип» (Journal/News/Company/Telegram/...)
  url            TEXT,                           -- Excel «Ссылка» (главный сайт)
  rss_url        TEXT,                           -- проставляется discover-rss
  enabled        BOOLEAN DEFAULT TRUE,
  parse_strategy TEXT,                           -- rss / request / telegram / playwright / none
  listing_url    TEXT,                           -- страница со списком новостей для request-источников
  listing_strategy TEXT,                         -- auto / links / cards (пока auto)
  listing_selector TEXT,                         -- CSS/XPath-подсказка для карточек листинга
  article_link_selector TEXT,                    -- CSS/XPath-подсказка для ссылок на статью
  article_date_selector TEXT,                    -- CSS/XPath-подсказка для даты публикации
  category       TEXT,
  update_frequency TEXT,                         -- Excel «Частота мониторинга»
  priority       NUMERIC DEFAULT 1.0,            -- из Excel «Рейтинг источника» (1..3)
  last_parsed_at TIMESTAMPTZ,
  last_seen_article_url TEXT,
  last_seen_published_at TIMESTAMPTZ,
  last_listing_hash TEXT,
  network_region TEXT NOT NULL DEFAULT 'auto',   -- auto / ru / external
  network_profile TEXT NOT NULL DEFAULT 'direct',-- direct / proxy / browser
  last_ru_probe_status TEXT,
  last_external_probe_status TEXT,
  external_required_reason TEXT,
  external_cooldown_until TIMESTAMPTZ,
  created_at     TIMESTAMPTZ DEFAULT now(),
  updated_at     TIMESTAMPTZ DEFAULT now()
);
-- Естественный ключ: бренд может иметь несколько каналов (сайт + Telegram) с одним
-- именем, но разным типом: это разные источники. Поэтому уникальность по (name, source_type).
CREATE UNIQUE INDEX IF NOT EXISTS idx_sources_name_type ON sources(name, source_type);
CREATE INDEX IF NOT EXISTS idx_sources_enabled_strategy ON sources(enabled, parse_strategy);

ALTER TABLE sources ADD COLUMN IF NOT EXISTS listing_url TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS listing_strategy TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS listing_selector TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS article_link_selector TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS article_date_selector TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS last_seen_article_url TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS last_seen_published_at TIMESTAMPTZ;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS last_listing_hash TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS network_region TEXT NOT NULL DEFAULT 'auto';
ALTER TABLE sources ADD COLUMN IF NOT EXISTS network_profile TEXT NOT NULL DEFAULT 'direct';
ALTER TABLE sources ADD COLUMN IF NOT EXISTS last_ru_probe_status TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS last_external_probe_status TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS external_required_reason TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS external_cooldown_until TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS idx_sources_last_seen_published_at ON sources(last_seen_published_at DESC);
CREATE INDEX IF NOT EXISTS idx_sources_network_region ON sources(network_region, enabled);

-- Архив источника (требование заказчика 12.09: «выключаем источник: не парсится больше,
-- уходит в архив, его статьи уходят из выборки»). Отдельно от `enabled`, потому что это
-- РАЗНЫЕ вещи: выключенный источник просто не опрашивается, но его накопленные статьи
-- продолжают висеть в ленте у всех (лента джойнит sources без условия на enabled).
-- Архивный: и не опрашивается, и не показывает свои статьи. Обратимо: NULL = активен.
-- Жёсткого DELETE нет намеренно: articles.source_id ссылается на sources БЕЗ ON DELETE,
-- то есть Postgres просто откажет удалить источник, у которого есть хоть одна статья.
ALTER TABLE sources ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS idx_sources_archived_at ON sources(archived_at) WHERE archived_at IS NOT NULL;

-- Дата начала сбора (решение владельца 06.11): статью, опубликованную раньше, сбор не берёт (рубеж OLD у всех
-- стратегий, `verdicts.old_cutoff`). Новому источнику база ставит дату на две недели раньше заведения, каким бы путём
-- он ни заводился (экран «Источники», Excel), чтобы подключение не тащило архив ленты в «Отбор»:
-- ФИПС 06.11 принёс 264 статьи с 2017 года, свежих среди них 27. Повторное заведение (ON CONFLICT) дату не трогает.
-- NULL: без границы, так у источников, заведённых до колонки. Нужен архив: UPDATE sources SET collect_since = NULL.
-- Колонка без значения по умолчанию, затем значение для новых строк: иначе now() легло бы и на прежние источники.
ALTER TABLE sources ADD COLUMN IF NOT EXISTS collect_since TIMESTAMPTZ;
ALTER TABLE sources ALTER COLUMN collect_since SET DEFAULT now() - interval '14 days';

-- =========================================================================
-- Статьи (сырые, до обработки)
-- =========================================================================
CREATE TABLE IF NOT EXISTS articles (
  id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_id      BIGINT NOT NULL REFERENCES sources(id),
  title          TEXT NOT NULL,
  url            TEXT NOT NULL,
  published_at   TIMESTAMPTZ,
  collected_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  raw_text       TEXT,
  text_truncated BOOLEAN DEFAULT FALSE,           -- RSS отдал обрезанный/сокращённый текст
  full_text_fetched_at TIMESTAMPTZ,
  full_text_status TEXT,                          -- ok / failed / too_short / no_gain / mismatch / blocked / paywall
                                                  -- no_gain: текст извлёкся нормально, но не вдвое длиннее
                                                  -- уже сохранённого: перезаписывать нечем, статья цела
  full_text_error TEXT,
  extraction_method TEXT,                         -- rss / lxml / trafilatura / selector
  language       TEXT,
  content_hash   TEXT,
  created_at     TIMESTAMPTZ DEFAULT now(),
  updated_at     TIMESTAMPTZ DEFAULT now()
);
-- body_hash: хэш САМОГО ТЕКСТА (в отличие от content_hash = заголовок+URL). Нужен,
-- чтобы ловить подмену «одно тело, многим статьям» (задача №24): без него на проде
-- накопилось 951 статья с побайтово общим телом, а всего чужое тело оказалось
-- у 10.4% видимой ленты.
ALTER TABLE articles ADD COLUMN IF NOT EXISTS body_hash TEXT;
-- text_tail: чужой хвост, отрезанный от конца текста (#140). raw_text || text_tail равно тексту,
-- как он пришёл на запись. По нему сверяются следующие статьи источника. body_hash считается
-- по тексту до среза: рубеж «то же тело» видит то, что видел всегда.
ALTER TABLE articles ADD COLUMN IF NOT EXISTS text_tail TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_articles_url ON articles(url);
CREATE INDEX IF NOT EXISTS idx_articles_content_hash ON articles(content_hash);
-- Составной: проверка «такое тело у этого источника уже есть» идёт всегда в паре.
CREATE INDEX IF NOT EXISTS idx_articles_source_body_hash ON articles(source_id, body_hash);
CREATE INDEX IF NOT EXISTS idx_articles_source_id ON articles(source_id);
CREATE INDEX IF NOT EXISTS idx_articles_published_at ON articles(published_at DESC);


-- =========================================================================
-- Карточки статей (рабочее представление в «Все статьи»): будущее
-- =========================================================================
-- Перепечатки: одна публикация, разошедшаяся по нескольким изданиям. Таблица
-- ГЛОБАЛЬНАЯ, в отличие от user_article_states.status='duplicate': перепечатка:
-- факт о материале, а не мнение конкретного пользователя.
--
-- Почему отдельная таблица, а не флаг в articles: запись обратима и объяснима.
-- Храним, ЧЕГО копия, чем измерено сходство и почему судья решил именно так:
-- без этого разбор жалобы «почему статья пропала» превращается в гадание, а
-- заказчик уже жаловался на исчезновение материалов.
--
-- Идёт ПОСЛЕ articles: обе ссылки ведут туда, и порядок блоков в этом файле
-- значим: блок исполняется сверху вниз одной транзакцией.
CREATE TABLE IF NOT EXISTS article_reprints (
  article_id     BIGINT PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
  primary_id     BIGINT NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
  similarity     NUMERIC,
  reason         TEXT,
  decided_by     TEXT NOT NULL DEFAULT 'ai',
  model          TEXT,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT article_reprints_not_self CHECK (article_id <> primary_id)
);

CREATE INDEX IF NOT EXISTS idx_article_reprints_primary ON article_reprints(primary_id);

CREATE TABLE IF NOT EXISTS article_cards (
  id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  article_id          BIGINT NOT NULL REFERENCES articles(id),
  summary             TEXT,
  summary_model       TEXT,
  summary_generated_at TIMESTAMPTZ,
  title_ru            TEXT,                       -- русский заголовок (перевод иностранных при суммаризации)
  relevant            BOOLEAN,                    -- AI-фильтр релевантности (Issue: AI-gate)
  relevance_reason    TEXT,
  relevance_model     TEXT,
  status              TEXT DEFAULT 'new',         -- new / digest / archive / noise / duplicate / rejected
                                                  -- ЛЕГАСИ: глобальная колонка, вытеснена user_article_states
  selected_for_digest BOOLEAN DEFAULT FALSE,
  digest_month        TEXT,
  analyst_comment     TEXT,
  created_at          TIMESTAMPTZ DEFAULT now(),
  updated_at          TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_article_cards_article_id ON article_cards(article_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_article_cards_article_unique ON article_cards(article_id);

-- =========================================================================
-- Скоринг: будущее
-- =========================================================================
CREATE TABLE IF NOT EXISTS scoring_criteria (
  id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name             TEXT NOT NULL,
  description      TEXT,
  weight           NUMERIC NOT NULL DEFAULT 0,
  keywords_json    JSONB,
  keywords_en_json JSONB,
  enabled          BOOLEAN DEFAULT TRUE,
  sort_order       INTEGER DEFAULT 0,
  created_at       TIMESTAMPTZ DEFAULT now(),
  updated_at       TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS article_scores (
  id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  article_id   BIGINT NOT NULL REFERENCES articles(id),
  model        TEXT,
  total_score  NUMERIC NOT NULL,
  score_label  TEXT,
  explanation  TEXT,
  created_at   TIMESTAMPTZ DEFAULT now(),
  updated_at   TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_article_scores_article_id ON article_scores(article_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_article_scores_article_unique ON article_scores(article_id);
-- Происхождение балла (сессия G, ADR 0002): каким профилем и каким набором критериев он
-- посчитан. NULL: балл до профилей, читается как business. Снимок: id, имя, вес и хэш
-- текста каждого критерия на момент оценки: по нему видно, хватит ли пересчёта без ИИ
-- (изменились только веса) или нужен новый вызов модели (тексты или набор другие).
ALTER TABLE article_scores ADD COLUMN IF NOT EXISTS profile TEXT;
ALTER TABLE article_scores ADD COLUMN IF NOT EXISTS criteria_snapshot JSONB;
-- Профили скоринга (сессия G, ADR 0002): «Бизнес-сигналы» (business) и «Технологический
-- радар» (tech_radar). Колонка с умолчанием, без UPDATE: строки, что были до профилей,
-- читаются как business, и лента считается тем же набором, что и раньше. Имя уникально в
-- пределах профиля: «Технологическая новизна» есть и в наборе радара, и в старом сиде.
-- Глобальный индекс имён снят: имя уникально в пределах профиля. Блок после article_scores:
-- порядок таблиц как у записи балла.
ALTER TABLE scoring_criteria ADD COLUMN IF NOT EXISTS profile TEXT NOT NULL DEFAULT 'business';
DO $$
BEGIN
  ALTER TABLE scoring_criteria
    ADD CONSTRAINT scoring_criteria_profile_check CHECK (profile IN ('business', 'tech_radar'));
EXCEPTION
  WHEN duplicate_object THEN NULL;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS idx_scoring_criteria_profile_name ON scoring_criteria(profile, name);
DROP INDEX IF EXISTS idx_scoring_criteria_name;

CREATE TABLE IF NOT EXISTS article_score_items (
  id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  article_score_id BIGINT NOT NULL REFERENCES article_scores(id),
  criterion_id     BIGINT NOT NULL REFERENCES scoring_criteria(id),
  keyword_score    NUMERIC,
  ai_score         NUMERIC,
  final_score      NUMERIC,
  rationale        TEXT,
  created_at       TIMESTAMPTZ DEFAULT now()
);

-- =========================================================================
-- Теги (иерархические): будущее
-- =========================================================================
CREATE TABLE IF NOT EXISTS tags (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  parent_id     BIGINT REFERENCES tags(id),
  name          TEXT NOT NULL,
  name_en       TEXT,
  description   TEXT,
  keywords_json JSONB,
  keywords_en_json JSONB,
  enabled       BOOLEAN DEFAULT TRUE,
  sort_order    INTEGER DEFAULT 0,
  created_at    TIMESTAMPTZ DEFAULT now(),
  updated_at    TIMESTAMPTZ DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tags_name_parent ON tags(name, (COALESCE(parent_id, 0)));
-- Стоп-слова (negative keywords) у родительских тегов: статья со стоп-словом исключается на этапе релевантности.
ALTER TABLE tags ADD COLUMN IF NOT EXISTS negative_keywords_json JSONB;

CREATE TABLE IF NOT EXISTS article_tags (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  article_id  BIGINT NOT NULL REFERENCES articles(id),
  tag_id      BIGINT NOT NULL REFERENCES tags(id),
  model       TEXT,
  confidence  NUMERIC,
  rationale   TEXT,
  created_at  TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_article_tags_article_id ON article_tags(article_id);
CREATE INDEX IF NOT EXISTS idx_article_tags_tag_id ON article_tags(tag_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_article_tags_article_unique ON article_tags(article_id);

-- =========================================================================
-- Месячные дайджесты: будущее
-- =========================================================================
CREATE TABLE IF NOT EXISTS monthly_digests (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     BIGINT,
  month       TEXT NOT NULL,                  -- YYYY-MM
  title       TEXT,
  status      TEXT DEFAULT 'draft',
  created_at  TIMESTAMPTZ DEFAULT now(),
  updated_at  TIMESTAMPTZ DEFAULT now()
);
ALTER TABLE monthly_digests ADD COLUMN IF NOT EXISTS user_id BIGINT;
DROP INDEX IF EXISTS idx_monthly_digests_month;
CREATE UNIQUE INDEX IF NOT EXISTS idx_monthly_digests_user_month ON monthly_digests(user_id, month);
CREATE UNIQUE INDEX IF NOT EXISTS idx_monthly_digests_shared_month ON monthly_digests(month) WHERE user_id IS NULL;

CREATE TABLE IF NOT EXISTS monthly_digest_items (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  digest_id   BIGINT NOT NULL REFERENCES monthly_digests(id),
  article_id  BIGINT NOT NULL REFERENCES articles(id),
  sort_order  INTEGER DEFAULT 0,
  section     TEXT,
  editor_note TEXT,
  created_at  TIMESTAMPTZ DEFAULT now()
);

-- =========================================================================
-- История выгрузок: будущее
-- =========================================================================
CREATE TABLE IF NOT EXISTS export_jobs (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  export_type   TEXT NOT NULL,                 -- hourly / monthly_digest
  format        TEXT,                           -- pdf / docx / csv
  status        TEXT,
  file_path     TEXT,
  error_message TEXT,
  started_at    TIMESTAMPTZ,
  finished_at   TIMESTAMPTZ
);

-- =========================================================================
-- Пользователи и сессии админки
-- =========================================================================
CREATE TABLE IF NOT EXISTS users (
  id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  email          TEXT NOT NULL UNIQUE,
  password_salt  TEXT NOT NULL,
  password_hash  TEXT NOT NULL,
  role           TEXT NOT NULL DEFAULT 'user',  -- 'admin' (всё+пользователи) | 'user' (свой срез, без настроек)
  created_at     TIMESTAMPTZ DEFAULT now(),
  updated_at     TIMESTAMPTZ DEFAULT now()
);

DO $$
BEGIN
  ALTER TABLE monthly_digests
    ADD CONSTRAINT monthly_digests_user_id_fkey
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE;
EXCEPTION
  WHEN duplicate_object THEN NULL;
END $$;

-- До #111, личное состояние пользователя: свои статусы статей и свой дайджест. С #111:
-- архив только для чтения: отметки общие (article_marks ниже), перенос: migrate-shared-marks.
CREATE TABLE IF NOT EXISTS user_article_states (
  user_id         BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  article_id      BIGINT NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
  status          TEXT NOT NULL DEFAULT 'new',  -- new / digest / archive / noise / duplicate
                                                -- archive скрывает из ленты (как noise/duplicate),
                                                -- но БЕЗ штрафа баллу качества источника
  analyst_comment TEXT,
  updated_at      TIMESTAMPTZ DEFAULT now(),
  PRIMARY KEY (user_id, article_id)
);
CREATE INDEX IF NOT EXISTS idx_user_article_states_user_status ON user_article_states(user_id, status);

-- 12.09.2026: статус `review` («На проверке») убран из набора (решение заказчика).
-- Существующие строки переводим в `new`, а НЕ в `archive`, хотя новый переход
-- «снял из дайджеста» ведёт именно в archive. Причина: `review` использовался как
-- «посмотрите, тут косяк»: 22.08 заказчика прямо просили ставить этот статус, чтобы
-- системно отловить дефекты. `archive` теперь СКРЫВАЕТ статью из ленты, и миграция в
-- него спрятала бы ровно те статьи, ради которых пометка ставилась. `new` возвращает
-- их в общий поток: ничего не теряется.
-- Идемпотентно: повторный запуск не находит строк и ничего не делает.
UPDATE user_article_states SET status = 'new' WHERE status = 'review';
-- Та же чистка в легаси-колонке article_cards.status (до #111 её читал разовый перенос
-- migrate_global_status_to_user), чтобы комментарии схемы не расходились с данными.
UPDATE article_cards SET status = 'new' WHERE status = 'review';

-- Общие отметки статей (#111, ADR 0004): одна строка на статью, кто бы её ни поставил.
-- Нет строки: «новая». Последний поставивший: set_by_user_id (учётку удалили: пусто,
-- отметка остаётся). user_article_states выше, архив личных отметок только для чтения:
-- приложение его не читает и не пишет (перенос: команда migrate-shared-marks).
CREATE TABLE IF NOT EXISTS article_marks (
  article_id      BIGINT PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
  status          TEXT NOT NULL DEFAULT 'new',  -- new / digest / archive / noise / duplicate
  analyst_comment TEXT,
  set_by_user_id  BIGINT REFERENCES users(id) ON DELETE SET NULL,
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_article_marks_status ON article_marks(status);

CREATE TABLE IF NOT EXISTS user_sessions (
  id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id        BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  session_token  TEXT NOT NULL UNIQUE,
  expires_at     TIMESTAMPTZ NOT NULL,
  created_at     TIMESTAMPTZ DEFAULT now(),
  last_seen_at   TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_user_sessions_token ON user_sessions(session_token);
CREATE INDEX IF NOT EXISTS idx_user_sessions_user_id ON user_sessions(user_id);

-- Допуск по коду (#113, admission.py). Время допуска пусто: учётка ждёт допуска; новые учётки
-- создаются без него. Учётки, которые были до колонки, допускаются один раз: при её
-- добавлении: повторный init-db не должен вернуть допуск тем, с кого его сняли.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                 WHERE table_schema = current_schema() AND table_name = 'users' AND column_name = 'admitted_at') THEN
    ALTER TABLE users ADD COLUMN admitted_at TIMESTAMPTZ;
    UPDATE users SET admitted_at = now();
  END IF;
END $$;

-- Учётку завели сами на экране входа (регистрация снова открыта 16.11), администратор за неё не ручался. Читают:
-- сообщение подтверждающим, потолки регистраций и сообщений с кодом, экран «Пользователи», list-users и назначение
-- первого администратора (ensure_admin_bootstrap такую учётку не берёт).
ALTER TABLE users ADD COLUMN IF NOT EXISTS self_registered BOOLEAN NOT NULL DEFAULT FALSE;

-- Код допуска: у учётки один действующий, новый заменяет прежний. Сам код не хранится: только
-- отпечаток (PBKDF2, как пароль). notify_job_id: задача отправки в Telegram (external-notify).
CREATE TABLE IF NOT EXISTS admission_codes (
  user_id        BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  code_salt      TEXT NOT NULL,
  code_hash      TEXT NOT NULL,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at     TIMESTAMPTZ NOT NULL,
  used_at        TIMESTAMPTZ,
  attempts       INTEGER NOT NULL DEFAULT 0,
  notify_job_id  BIGINT,
  sent_at        TIMESTAMPTZ,
  send_error     TEXT
);

-- Попытки входа и регистрации (защита входа 16.11.2026, auth_limits.py): лимиты с адреса и на почту считаются по этим
-- строкам. Почта нормализованная, в том числе несуществующая; адрес NULL, если он внутренний (заголовку адреса не
-- поверили) или неизвестен. Исход: pending (ждёт итога, считается неудачей), ok (верный пароль), bad_password,
-- bad_code (пароль верный, код допуска нет), done (заявка регистрации). forgiven: снято командой auth-unlock, в лимиты
-- не идёт. Строки старше AUTH_ATTEMPTS_RETENTION_DAYS удаляет maintenance-cleanup.
CREATE TABLE IF NOT EXISTS auth_attempts (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind        TEXT NOT NULL,
  client_ip   TEXT,
  email       TEXT NOT NULL,
  outcome     TEXT NOT NULL DEFAULT 'pending',
  forgiven    BOOLEAN NOT NULL DEFAULT FALSE,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_auth_attempts_ip ON auth_attempts (client_ip, created_at);
CREATE INDEX IF NOT EXISTS idx_auth_attempts_email ON auth_attempts (email, created_at);

-- =========================================================================
-- Дочерние общества: список «дочка → мать» для фильтра «всё про компанию»
-- =========================================================================
-- Решение владельца 20.10: клик по компании в фильтре показывает и её дочерние общества по цепочке
-- (Газпром → Газпром нефть → Газпромнефть-Заполярье). Список ведут на экране «Дочерние общества»
-- (company_parents.py, db/company_parents_repo.py): правка действует сразу, без выката. Не в справочнике
-- карточки (signal_card_dictionaries.json): его версия входит в рецепт карточки, правка списка там
-- означала бы повторную оплату прогона по истории. Имена как написаны: одна ли это компания (форма
-- собственности, регистр, падеж) решает правило при сверке, поэтому уникального ключа нет; одну мать у
-- дочки и отсутствие циклов держит проверка API под блокировкой таблицы. Учётку автора удалили: пусто.
-- Блок после users (ссылка на неё). На живой базе: этим же CREATE до выката кода, без init-db.
CREATE TABLE IF NOT EXISTS company_parents (
  id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  child_name   TEXT NOT NULL,
  parent_name  TEXT NOT NULL,
  note         TEXT,
  created_by   BIGINT REFERENCES users(id) ON DELETE SET NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- «Главное в выпуске» (#162): строка на раздел месяца, пишет человек на экране «Дайджест»; строки нет: перечень рубрик
-- раздела (digest_materials.cover). Не в черновике выпуска: он нужен только письму и DOCX (ADR 0006).
CREATE TABLE IF NOT EXISTS issue_highlights (
  month        TEXT NOT NULL,          -- ГГГГ-ММ
  section      TEXT NOT NULL,          -- business / technology
  text         TEXT NOT NULL,
  updated_by   BIGINT REFERENCES users(id) ON DELETE SET NULL,
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (month, section)
);

-- Описание Компании для агента гипотезы (#162, #163): строка на сохранение, действует последняя; прежние видно на
-- экране «Описание Компании» (кто и когда правил). Вносится только публичная версия, утверждённая заказчиком; текста нет ни в
-- репозитории, ни в брендинге выпуска.
CREATE TABLE IF NOT EXISTS company_descriptions (
  id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  text         TEXT NOT NULL,
  created_by   BIGINT REFERENCES users(id) ON DELETE SET NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- =========================================================================
-- Метрики AI-обработки (для Issue #10)
-- =========================================================================
CREATE TABLE IF NOT EXISTS ai_processing_runs (
  id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  job_id          BIGINT,                        -- фоновая задача-источник (идемпотентность биллинга, баг H1/T2)
  article_id      BIGINT REFERENCES articles(id),
  stage           TEXT NOT NULL,                 -- summary / tagging / scoring / digest
  provider        TEXT NOT NULL DEFAULT 'openai',
  model           TEXT,
  language        TEXT,
  input_tokens    INTEGER DEFAULT 0,
  output_tokens   INTEGER DEFAULT 0,
  total_tokens    INTEGER DEFAULT 0,
  cost_usd        NUMERIC DEFAULT 0,
  status          TEXT NOT NULL DEFAULT 'ok',
  error_message   TEXT,
  created_at      TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_ai_runs_stage_language ON ai_processing_runs(stage, language);
CREATE INDEX IF NOT EXISTS idx_ai_runs_article_id ON ai_processing_runs(article_id);

-- =========================================================================
-- Фоновые задачи API: тяжелые операции не должны блокировать web-request
-- =========================================================================
CREATE TABLE IF NOT EXISTS background_jobs (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id       BIGINT REFERENCES users(id) ON DELETE SET NULL,
  kind          TEXT NOT NULL,                  -- digest_export / process_articles / scrape_source / diagnose_source
  queue_name    TEXT NOT NULL DEFAULT 'default',
  status        TEXT NOT NULL DEFAULT 'queued', -- queued / running / ok / failed
  progress      NUMERIC NOT NULL DEFAULT 0,
  attempts      INTEGER NOT NULL DEFAULT 0,
  max_attempts  INTEGER NOT NULL DEFAULT 3,
  run_after     TIMESTAMPTZ NOT NULL DEFAULT now(),
  payload_json  JSONB NOT NULL DEFAULT '{}'::jsonb,
  result_json   JSONB,
  error_message TEXT,
  execution_region TEXT NOT NULL DEFAULT 'ru',
  capability    TEXT,
  claimed_by    TEXT,
  lease_token_hash TEXT,
  lease_expires_at TIMESTAMPTZ,
  last_heartbeat_at TIMESTAMPTZ,
  ai_started_at TIMESTAMPTZ,               -- локальная AI-обработка сделала первый вызов модели
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at    TIMESTAMPTZ,
  finished_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_background_jobs_status_created ON background_jobs(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_background_jobs_kind_created ON background_jobs(kind, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_background_jobs_queue_ready ON background_jobs(queue_name, status, run_after, created_at);
-- ВНИМАНИЕ: индекс по user_id создаётся НИЖЕ, в идемпотентной секции: ПОСЛЕ
-- `ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS user_id`. Здесь (в CREATE-секции)
-- его держать нельзя: на существующей БД `CREATE TABLE IF NOT EXISTS`: no-op, колонки
-- user_id ещё нет → init-db падает `column "user_id" does not exist`.

-- =========================================================================
-- Разведка источников и обратная связь
-- =========================================================================
CREATE TABLE IF NOT EXISTS signal_feedback_events (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  article_id  BIGINT REFERENCES articles(id) ON DELETE CASCADE,
  signal_id   BIGINT,
  signal_evidence_id BIGINT,
  source_url  TEXT,
  signal_title TEXT,
  user_id     BIGINT REFERENCES users(id) ON DELETE SET NULL,
  event_type  TEXT NOT NULL,                  -- added_to_digest / marked_noise / marked_duplicate / tag_changed / score_changed / status_changed / comment_added
  old_value   TEXT,
  new_value   TEXT,
  comment     TEXT,
  verdict     TEXT,
  reason      TEXT,
  corrected_title TEXT,
  corrected_thesis TEXT,
  duplicate_of_signal_id BIGINT,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_signal_feedback_article_created ON signal_feedback_events(article_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_feedback_user_created ON signal_feedback_events(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_feedback_event_created ON signal_feedback_events(event_type, created_at DESC);

-- =========================================================================
-- Обратная связь человека: оценки + комментарий (требование владельца 12.09)
-- =========================================================================
-- Зачем отдельная таблица, а не signal_feedback_events: та: append-only ЖУРНАЛ
-- («статус сменился с X на Y»), а это ДОКУМЕНТ, который автор правит. Разные формы
-- жизни. Журнал отвечает «что произошло», эта таблица: «что человек об этом думает».
--
-- Поля выбраны не из головы: ровно так заказчик уже пишет ОС руками (чат 10.09):
-- «1. Корректировка названия… 2. Статья интересная и актуальная. 3. Источник отличный.
-- 4. Перевод: walking island rig → шагающая буровая…». Отсюда три оценки и текст.
--
-- article_id и source_id оба необязательны, но хотя бы один обязан быть: ОС бывает
-- и про конкретный сигнал, и про источник целиком («канал никто не ведёт»).
-- Оценка по источнику проставляется и при ОС о сигнале: тогда source_id берётся
-- из статьи, и накопленное можно свернуть по источнику без джойнов по всей ленте.
CREATE TABLE IF NOT EXISTS feedback_entries (
  id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id        BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  article_id     BIGINT REFERENCES articles(id) ON DELETE CASCADE,
  source_id      BIGINT REFERENCES sources(id) ON DELETE CASCADE,
  reason         TEXT,        -- быстрая причина в один клик (см. FEEDBACK_REASONS)
  usefulness     SMALLINT,    -- 1..5 «полезен ли сигнал»
  translation    SMALLINT,    -- 1..5 «качество перевода и заголовка»
  source_quality SMALLINT,    -- 1..5 «стоит ли держать этот источник»
  comment        TEXT,        -- свободный текст: правки терминов, предостережения
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT feedback_entries_target_not_empty
    CHECK (article_id IS NOT NULL OR source_id IS NOT NULL),
  CONSTRAINT feedback_entries_scores_in_range
    CHECK (
      (usefulness     IS NULL OR usefulness     BETWEEN 1 AND 5) AND
      (translation    IS NULL OR translation    BETWEEN 1 AND 5) AND
      (source_quality IS NULL OR source_quality BETWEEN 1 AND 5)
    )
);
-- Одна карточка ОС на пару «человек × сигнал»: повторное сохранение правит её,
-- а не плодит дубли. Для ОС об источнике без статьи: своя пара.
CREATE UNIQUE INDEX IF NOT EXISTS idx_feedback_user_article
  ON feedback_entries(user_id, article_id) WHERE article_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_feedback_user_source_only
  ON feedback_entries(user_id, source_id) WHERE article_id IS NULL AND source_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_feedback_source_created ON feedback_entries(source_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_feedback_reason_created ON feedback_entries(reason, created_at DESC);

CREATE TABLE IF NOT EXISTS source_quality_snapshots (
  id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_id           BIGINT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
  period_from         TIMESTAMPTZ NOT NULL,
  period_to           TIMESTAMPTZ NOT NULL,
  articles_found      INTEGER NOT NULL DEFAULT 0,
  articles_processed  INTEGER NOT NULL DEFAULT 0,
  relevant_count      INTEGER NOT NULL DEFAULT 0,
  rejected_count      INTEGER NOT NULL DEFAULT 0,
  avg_score           NUMERIC,
  digest_count        INTEGER NOT NULL DEFAULT 0,
  duplicate_count     INTEGER NOT NULL DEFAULT 0,
  noise_count         INTEGER NOT NULL DEFAULT 0,
  processing_cost_usd NUMERIC NOT NULL DEFAULT 0,
  quality_score       NUMERIC NOT NULL DEFAULT 0,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_source_quality_source_period ON source_quality_snapshots(source_id, period_to DESC);
CREATE INDEX IF NOT EXISTS idx_source_quality_score ON source_quality_snapshots(quality_score DESC, period_to DESC);

-- Сторож вёрстки источников (source_watch.py): проверка раз в сутки по каждому включённому источнику, строка на
-- источник и проверку. verdict: ok, silent (молчит дольше обычного для себя), feed_failed (лента не открывается),
-- feed_empty (лента открылась, но статей в ней нет: HTML вместо RSS, ошибка в теле, 0 ссылок), feed_frozen (свежайшая
-- запись ленты старше порога), unknown (сама проверка упала); второй шаг (source_watch_passport.py): article_drift
-- (контрольные статьи извлекаются иначе), same_text (одно начало текста у разных статей), feed_misses (лента
-- пропускает свежие статьи или отдаёт не статьи), layout_changed (сменилась вёрстка). details.partial: ручная
-- проверка части источников; details.second_step: подробности второго шага. notified: строка, по которой ушло
-- сообщение админам.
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

-- Паспорт источника для второго шага сторожа вёрстки (source_watch_passport.py): контрольные статьи с эталоном,
-- снятым свежим извлечением, и версией кода разбора при нём; каркас ленты и общая часть каркаса контрольных статей
-- (layout: эталон, новый каркас, ждущий подтверждения, подтверждённая смена); judged: какой замер NL уже судили и его
-- находки; когда источнику NL ушёл план проверки в задаче сбора.
CREATE TABLE IF NOT EXISTS source_watch_passports (
  source_id          BIGINT PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
  controls           JSONB NOT NULL DEFAULT '[]'::jsonb,
  layout             JSONB NOT NULL DEFAULT '{}'::jsonb,
  extraction_version TEXT NOT NULL DEFAULT '',
  judged             JSONB NOT NULL DEFAULT '{}'::jsonb,
  nl_planned_at      TIMESTAMPTZ,
  updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS source_candidates (
  id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  url                 TEXT NOT NULL,
  normalized_domain   TEXT NOT NULL,
  name                TEXT,
  candidate_type      TEXT,                    -- newsroom / media / company / rss / blog / unknown
  status              TEXT NOT NULL DEFAULT 'new',
  discovered_by       TEXT NOT NULL DEFAULT 'manual',
  discovery_reason    TEXT,
  topic               TEXT,
  expected_tags_json  JSONB,
  confidence          NUMERIC,
  tested_articles     INTEGER NOT NULL DEFAULT 0,
  relevant_articles   INTEGER NOT NULL DEFAULT 0,
  avg_score           NUMERIC,
  duplicate_count     INTEGER NOT NULL DEFAULT 0,
  noise_count         INTEGER NOT NULL DEFAULT 0,
  recommended_action  TEXT,
  review_comment      TEXT,
  approved_source_id  BIGINT REFERENCES sources(id) ON DELETE SET NULL,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_source_candidates_url ON source_candidates(url);
CREATE INDEX IF NOT EXISTS idx_source_candidates_status_created ON source_candidates(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_source_candidates_domain ON source_candidates(normalized_domain);

CREATE TABLE IF NOT EXISTS source_candidate_articles (
  id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  candidate_id        BIGINT NOT NULL REFERENCES source_candidates(id) ON DELETE CASCADE,
  title               TEXT NOT NULL,
  url                 TEXT NOT NULL,
  published_at        TIMESTAMPTZ,
  raw_text            TEXT,
  language            TEXT,
  text_chars          INTEGER NOT NULL DEFAULT 0,
  prefilter_keep      BOOLEAN,
  prefilter_reason    TEXT,
  relevant            BOOLEAN,
  relevance_reason    TEXT,
  relevance_model     TEXT,
  summary             TEXT,
  summary_model       TEXT,
  title_ru            TEXT,
  tag_id              BIGINT REFERENCES tags(id) ON DELETE SET NULL,
  tag_confidence      NUMERIC,
  tag_rationale       TEXT,
  tag_model           TEXT,
  total_score         NUMERIC,
  score_label         TEXT,
  score_explanation   TEXT,
  score_items_json    JSONB,
  score_model         TEXT,
  processing_status   TEXT NOT NULL DEFAULT 'new', -- new / ok / rejected / error
  error_message       TEXT,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_source_candidate_articles_url ON source_candidate_articles(candidate_id, url);
CREATE INDEX IF NOT EXISTS idx_source_candidate_articles_candidate ON source_candidate_articles(candidate_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_source_candidate_articles_status ON source_candidate_articles(candidate_id, processing_status);

CREATE TABLE IF NOT EXISTS agent_tasks (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind          TEXT NOT NULL,                  -- discover_sources / test_source_candidate / recheck_source_quality / recommend_schedule_changes
  status        TEXT NOT NULL DEFAULT 'planned',
  topic         TEXT,
  payload_json  JSONB NOT NULL DEFAULT '{}'::jsonb,
  result_json   JSONB,
  budget_json   JSONB,
  error_message TEXT,
  started_at    TIMESTAMPTZ,
  finished_at   TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_agent_tasks_status_created ON agent_tasks(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_tasks_kind_created ON agent_tasks(kind, created_at DESC);

CREATE TABLE IF NOT EXISTS agent_runs (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind          TEXT NOT NULL,
  status        TEXT NOT NULL DEFAULT 'running',
  trigger       TEXT,
  payload_json  JSONB NOT NULL DEFAULT '{}'::jsonb,
  result_json   JSONB NOT NULL DEFAULT '{}'::jsonb,
  error_message TEXT,
  started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at   TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_agent_runs_status_created ON agent_runs(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_runs_kind_created ON agent_runs(kind, created_at DESC);

CREATE TABLE IF NOT EXISTS agent_actions (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id      BIGINT REFERENCES agent_runs(id) ON DELETE SET NULL,
  task_id     BIGINT REFERENCES agent_tasks(id) ON DELETE CASCADE,
  action_type TEXT NOT NULL,
  input_json  JSONB NOT NULL DEFAULT '{}'::jsonb,
  output_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  cost_usd    NUMERIC NOT NULL DEFAULT 0,
  duration_ms INTEGER,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_agent_actions_run_created ON agent_actions(run_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_actions_task_created ON agent_actions(task_id, created_at);
CREATE INDEX IF NOT EXISTS idx_agent_actions_type_created ON agent_actions(action_type, created_at DESC);

CREATE TABLE IF NOT EXISTS agent_memory (
  id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  memory_key      TEXT NOT NULL UNIQUE,
  memory_type     TEXT NOT NULL,
  subject         TEXT NOT NULL,
  status          TEXT NOT NULL DEFAULT 'active',
  score           NUMERIC NOT NULL DEFAULT 0,
  facts_json      JSONB NOT NULL DEFAULT '{}'::jsonb,
  last_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_agent_memory_type_score ON agent_memory(memory_type, score DESC, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_memory_subject ON agent_memory(subject);

-- =========================================================================
-- Радар технологических сигналов
-- =========================================================================
CREATE TABLE IF NOT EXISTS signal_radar_topics (
  id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name              TEXT NOT NULL UNIQUE,
  description       TEXT,
  query_seeds_json  JSONB NOT NULL DEFAULT '[]'::jsonb,
  industry_scope_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  enabled           BOOLEAN NOT NULL DEFAULT TRUE,
  sort_order        INTEGER NOT NULL DEFAULT 0,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS signals (
  id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  signal_key        TEXT NOT NULL UNIQUE,
  title             TEXT NOT NULL,
  title_ru          TEXT,
  theme             TEXT NOT NULL,
  summary           TEXT,
  thesis            TEXT,
  transferability   TEXT,
  maturity          TEXT NOT NULL DEFAULT 'watch', -- reject / watch / shortlist / proven
  confidence        NUMERIC NOT NULL DEFAULT 0,
  score             NUMERIC NOT NULL DEFAULT 0,
  why_now           TEXT,
  why_not_noise     TEXT,
  companies_json    JSONB NOT NULL DEFAULT '[]'::jsonb,
  industries_json   JSONB NOT NULL DEFAULT '[]'::jsonb,
  evidence_count    INTEGER NOT NULL DEFAULT 0,
  first_seen_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_signals_maturity_score ON signals(maturity, score DESC, last_seen_at DESC);
CREATE INDEX IF NOT EXISTS idx_signals_theme_seen ON signals(theme, last_seen_at DESC);

-- Материалы коллег из Telegram (бот tg_materials_bot.py на NL): ссылка, файл или событие
-- своими словами и оценка автора по шкале эксперта заказчика (те же вердикты, что у карточки радара,
-- signal_feedback._normalize_verdict). Не статья: у материала нет источника в каталоге, и
-- в articles его взяли бы дозагрузка, гейт релевантности и дедуп (тот же довод, что у
-- documents). Карточка сигнала из материала: следующий шаг (signal_id), пока: хранение.
-- Повтор отправки после сбоя связи NL↔ядро не двоит материал: ключ: сообщение бота с
-- карточкой подтверждения (tg_chat_id, tg_message_id).
CREATE TABLE IF NOT EXISTS colleague_materials (
  id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind             TEXT NOT NULL,             -- link / file / event
  title            TEXT NOT NULL,
  description      TEXT NOT NULL,
  url              TEXT,                      -- у link
  companies_json   JSONB NOT NULL DEFAULT '[]'::jsonb,
  verdict          TEXT NOT NULL,
  verdict_comment  TEXT,
  file_name        TEXT,                      -- исходное имя, ТОЛЬКО для показа
  file_path        TEXT,                      -- на томе документов, имя генерируется
  file_size        BIGINT,
  tg_chat_id       BIGINT NOT NULL,
  tg_message_id    BIGINT NOT NULL,
  tg_user_id       BIGINT NOT NULL,
  tg_username      TEXT,
  tg_author        TEXT NOT NULL,             -- имя, как его видно в Telegram
  signal_id        BIGINT REFERENCES signals(id) ON DELETE SET NULL,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_colleague_materials_tg_message
  ON colleague_materials(tg_chat_id, tg_message_id);
CREATE INDEX IF NOT EXISTS idx_colleague_materials_created ON colleague_materials(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_colleague_materials_tg_user ON colleague_materials(tg_user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS signal_evidence (
  id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  signal_id         BIGINT REFERENCES signals(id) ON DELETE CASCADE,
  article_id        BIGINT REFERENCES articles(id) ON DELETE SET NULL,
  source_url        TEXT NOT NULL,
  title             TEXT NOT NULL,
  title_ru          TEXT,
  publisher         TEXT,
  published_at      TIMESTAMPTZ,
  evidence_type     TEXT NOT NULL DEFAULT 'article',
  extracted_fact    TEXT,
  summary_ru        TEXT,
  strength          NUMERIC NOT NULL DEFAULT 0,
  raw_payload_json  JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_signal_evidence_url ON signal_evidence(source_url);
CREATE INDEX IF NOT EXISTS idx_signal_evidence_signal ON signal_evidence(signal_id, strength DESC);
CREATE INDEX IF NOT EXISTS idx_signal_evidence_article ON signal_evidence(article_id);

CREATE TABLE IF NOT EXISTS signal_generation_runs (
  id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  background_job_id BIGINT REFERENCES background_jobs(id) ON DELETE SET NULL,
  trigger           TEXT,
  status            TEXT NOT NULL DEFAULT 'running',
  config_json       JSONB NOT NULL DEFAULT '{}'::jsonb,
  result_json       JSONB NOT NULL DEFAULT '{}'::jsonb,
  error_message     TEXT,
  started_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at       TIMESTAMPTZ,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_signal_generation_runs_status_created ON signal_generation_runs(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_generation_runs_job ON signal_generation_runs(background_job_id);

CREATE TABLE IF NOT EXISTS signal_training_examples (
  id                     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  generation_run_id      BIGINT REFERENCES signal_generation_runs(id) ON DELETE SET NULL,
  signal_id              BIGINT REFERENCES signals(id) ON DELETE SET NULL,
  feedback_event_id      BIGINT REFERENCES signal_feedback_events(id) ON DELETE SET NULL,
  topic                  TEXT NOT NULL,
  signal_key             TEXT,
  pipeline_verdict       TEXT NOT NULL,
  input_json             JSONB NOT NULL DEFAULT '{}'::jsonb,
  raw_output_json        JSONB NOT NULL DEFAULT '{}'::jsonb,
  normalized_output_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_signal_training_examples_run ON signal_training_examples(generation_run_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_training_examples_signal ON signal_training_examples(signal_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_training_examples_verdict ON signal_training_examples(pipeline_verdict, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_training_examples_topic ON signal_training_examples(topic);

CREATE TABLE IF NOT EXISTS user_signal_states (
  user_id         BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  signal_id       BIGINT NOT NULL REFERENCES signals(id) ON DELETE CASCADE,
  status          TEXT NOT NULL DEFAULT 'watch',  -- watch / digest / archive / noise / duplicate
  analyst_comment TEXT,
  updated_at      TIMESTAMPTZ DEFAULT now(),
  PRIMARY KEY (user_id, signal_id)
);
CREATE INDEX IF NOT EXISTS idx_user_signal_states_user_status ON user_signal_states(user_id, status);

-- Общие отметки карточек радара (#111): как article_marks; нет строки: «наблюдать».
-- user_signal_states выше: архив личных отметок только для чтения.
CREATE TABLE IF NOT EXISTS signal_marks (
  signal_id       BIGINT PRIMARY KEY REFERENCES signals(id) ON DELETE CASCADE,
  status          TEXT NOT NULL DEFAULT 'watch',  -- watch / digest / archive / noise / duplicate
  analyst_comment TEXT,
  set_by_user_id  BIGINT REFERENCES users(id) ON DELETE SET NULL,
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_signal_marks_status ON signal_marks(status);

-- Перенос личных отметок в общие (#111), запись «сделан», одна строка: повторный запуск ничего
-- не меняет, сверка только чтением берёт отсюда основу и первый открытый месяц на момент переноса.
CREATE TABLE IF NOT EXISTS shared_marks_migration (
  id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  base_user_id   BIGINT NOT NULL,
  open_from      TEXT NOT NULL,  -- «ГГГГ-ММ»: месяцы раньше: закрытые на момент переноса
  report_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
  done_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_shared_marks_migration_once ON shared_marks_migration ((TRUE));

CREATE TABLE IF NOT EXISTS signal_agent_memory (
  id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  memory_key      TEXT NOT NULL UNIQUE,
  memory_type     TEXT NOT NULL,
  subject         TEXT NOT NULL,
  status          TEXT NOT NULL DEFAULT 'active',
  score           NUMERIC NOT NULL DEFAULT 0,
  facts_json      JSONB NOT NULL DEFAULT '{}'::jsonb,
  last_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_signal_agent_memory_type_score ON signal_agent_memory(memory_type, score DESC, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_agent_memory_subject_hash ON signal_agent_memory((md5(subject)));

-- Idempotent upgrades for databases initialized before these columns existed.
ALTER TABLE article_cards ADD COLUMN IF NOT EXISTS summary_model TEXT;
ALTER TABLE article_cards ADD COLUMN IF NOT EXISTS summary_generated_at TIMESTAMPTZ;
ALTER TABLE article_cards ADD COLUMN IF NOT EXISTS title_ru TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS title_ru TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS summary TEXT;
-- Дедуп радара (18.09): дубль не удаляем, а скрываем со ссылкой на главную карточку.
ALTER TABLE signals ADD COLUMN IF NOT EXISTS merged_into_signal_id BIGINT REFERENCES signals(id) ON DELETE SET NULL;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS merge_reason TEXT;
CREATE INDEX IF NOT EXISTS idx_signals_merged_into ON signals(merged_into_signal_id) WHERE merged_into_signal_id IS NOT NULL;
-- Ревью пачки (21.09): насколько сигнал интересен НА ФОНЕ своей пачки и почему.
ALTER TABLE signals ADD COLUMN IF NOT EXISTS interest_score NUMERIC;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS why_interesting TEXT;
-- Качество радара (замечания эксперта заказчика 29.09): поля судьи и архив. Скрытие: в видимости карточки
-- (repository._RADAR_VISIBLE_SQL), карточка при этом хранится. NULL: карточка до правки.
ALTER TABLE signals ADD COLUMN IF NOT EXISTS signal_category TEXT;     -- technology / business / other
ALTER TABLE signals ADD COLUMN IF NOT EXISTS event_date DATE;          -- дата самого события
ALTER TABLE signals ADD COLUMN IF NOT EXISTS mixed_events BOOLEAN;     -- ссылки о разных событиях
ALTER TABLE signals ADD COLUMN IF NOT EXISTS mixed_events_reason TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS score_profile TEXT;       -- чем посчитан score (tech_radar)
ALTER TABLE signals ADD COLUMN IF NOT EXISTS score_items_json JSONB;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS criteria_snapshot JSONB;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS archive_reason TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS oilfield_relevance TEXT;  -- direct / transferable / none
ALTER TABLE signals ADD COLUMN IF NOT EXISTS oilfield_application TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS filter_stage TEXT;   -- search / judge / review / judge_error
ALTER TABLE signals ADD COLUMN IF NOT EXISTS filter_reason TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS verdict_reason TEXT;     -- почему такое решение (судья)
ALTER TABLE signals ADD COLUMN IF NOT EXISTS decision_log JSONB;      -- ход решения: [{stage, text}]
-- Единое хранилище сигналов (#95, ADR 0003): сигнал ленты: принятая отбором статья
-- (origin_article_id: её главная публикация), находка поиска: радар. Прежние: радар.
ALTER TABLE signals ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'radar';  -- radar / feed
ALTER TABLE signals ADD COLUMN IF NOT EXISTS origin_article_id BIGINT REFERENCES articles(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_signals_origin_article ON signals(origin_article_id) WHERE origin_article_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_signals_origin_category ON signals(origin, signal_category);
-- Карточка сигнала (#96, ADR 0003): атрибуты агента «Карточка сигнала». Зрелость технологии:
-- technology_maturity: maturity (watch / shortlist / proven): подтверждённость радара, не зрелость.
-- Дата события, связь с нефтесервисом, применение и «почему важно»: прежние поля судьи радара.
ALTER TABLE signals ADD COLUMN IF NOT EXISTS event_type TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS region TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS technology_class TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS technology_maturity TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS participants_json JSONB;  -- [{name, quote, verified, country}]
-- Страны события (#137): до трёх имён справочника стран у кода (signal_card_countries); страна участника: в его
-- записи participants_json.
ALTER TABLE signals ADD COLUMN IF NOT EXISTS event_countries TEXT[];
ALTER TABLE signals ADD COLUMN IF NOT EXISTS event_date_source TEXT;   -- из текста / по дате публикации / не определено
ALTER TABLE signals ADD COLUMN IF NOT EXISTS card_set_by JSONB;        -- {поле: agent / radar_judge / human}
ALTER TABLE signals ADD COLUMN IF NOT EXISTS card_recipe JSONB;        -- инструкция, модель, справочники, время
-- Кто поставил значения судьи у находок радара до #96 (новые пишет upsert_signal). Повторный прогон
-- строк не находит: после него card_set_by у находок радара не пуст.
UPDATE signals SET card_set_by = jsonb_strip_nulls(jsonb_build_object(
    'event_date', CASE WHEN event_date IS NOT NULL THEN 'radar_judge' END,
    'oilfield_relevance', CASE WHEN oilfield_relevance IS NOT NULL THEN 'radar_judge' END,
    'oilfield_application', CASE WHEN COALESCE(oilfield_application, '') <> '' THEN 'radar_judge' END,
    'why_interesting', CASE WHEN COALESCE(why_interesting, '') <> '' THEN 'radar_judge' END))
WHERE origin = 'radar' AND card_set_by IS NULL;
-- Агент «Отбор» (#130, ADR 0005): единственный решает «брать или нет». Решение, у сигнала: отрасль, связь и
-- применение (прежние поля связи, источник «otbor» в card_set_by), категория, код причины отказа; у отклонённой
-- maturity = 'reject' («Решение платформы»). Нет решения, сбой: технический (шаг повторит) или ответ не по
-- правилам (без повтора). Отклонённое и сбой: разделы для админа (db/rejected_sections.py).
ALTER TABLE signals ADD COLUMN IF NOT EXISTS industry TEXT;              -- oilfield_services / oil_gas / other_industry
ALTER TABLE signals ADD COLUMN IF NOT EXISTS otbor_decision TEXT;        -- accept / reject; NULL: «Отбор» не решал
ALTER TABLE signals ADD COLUMN IF NOT EXISTS reject_reason TEXT;         -- код причины отказа (otbor_dictionaries.json)
ALTER TABLE signals ADD COLUMN IF NOT EXISTS otbor_disputed TEXT;        -- пометка «спорное»: почему
ALTER TABLE signals ADD COLUMN IF NOT EXISTS otbor_failure TEXT;         -- technical / invalid_answer, пока решения нет
ALTER TABLE signals ADD COLUMN IF NOT EXISTS otbor_failure_reason TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS otbor_recipe JSONB;         -- инструкция, модель, справочники, время, задача
-- Статью с selector = 'otbor' (с 08.11 каждую новую: флаг OTBOR_ENABLED и гейт ленты сняты) решает «Отбор»:
-- пока решения нет, её не видно (feed_window.visible_sql) и обработка ленты её не берёт.
ALTER TABLE articles ADD COLUMN IF NOT EXISTS selector TEXT;             -- otbor; NULL: гейт ленты
CREATE INDEX IF NOT EXISTS idx_articles_otbor ON articles(collected_at) WHERE selector = 'otbor';
-- Радар и материалы коллег через «Отбор» (#131): находку поиска и материал коллеги (с 08.11 всегда, флаг снят)
-- решает он (signals.selector = 'otbor'); пока решения нет, сигнал не виден нигде. Материал коллеги:
-- сигнал происхождения material; какой итог «Отбора» автору уже сообщил бот, notified_outcome (silent: итог не
-- сообщается, otbor-materials --silent); оценка автора:
-- блок ОС с его именем из Telegram (author).
ALTER TABLE signals ADD COLUMN IF NOT EXISTS selector TEXT;              -- otbor; NULL: прежние правила
CREATE INDEX IF NOT EXISTS idx_signals_otbor_waiting ON signals(created_at)
  WHERE selector = 'otbor' AND otbor_decision IS NULL;
ALTER TABLE colleague_materials ADD COLUMN IF NOT EXISTS notified_outcome TEXT;
ALTER TABLE colleague_materials ADD COLUMN IF NOT EXISTS notified_at TIMESTAMPTZ;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS author TEXT; -- кто оставил блок, если не учётка
-- «Карточка» в конвейере «Отбора» (#132): дата события с точностью (у месяца и года: первый день периода, как
-- период её читает только код с точностью); возврат в «Отбор», если «Карточка» нашла в тексте дату события старше
-- 180 дней (один раз; что нашла, во входе «Отбора»); баллы второго вызова по профилю категории: ступень, рецепт с
-- итогами в двух вариантах подмешивания ключевых слов; «не тот блок»: баллы пересчитываются. У «другого»
-- «Решения платформы» нет: maturity может быть пусто.
ALTER TABLE signals ADD COLUMN IF NOT EXISTS event_date_precision TEXT;  -- day / month / year; NULL: день (до #132)
ALTER TABLE signals ADD COLUMN IF NOT EXISTS otbor_returns INTEGER NOT NULL DEFAULT 0;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS otbor_return_fact TEXT;    -- что нашла «Карточка»: во вход «Отбора»
ALTER TABLE signals ADD COLUMN IF NOT EXISTS score_band TEXT;           -- strong / useful / watch / weak
ALTER TABLE signals ADD COLUMN IF NOT EXISTS scores_recipe JSONB;       -- второй вызов: инструкция, модель, итоги
ALTER TABLE signals ADD COLUMN IF NOT EXISTS scores_stale_since TIMESTAMPTZ;  -- «не тот блок»: пересчитываются
-- Когда публикация пошла дальше «Отбора» (его решение «брать» или возврат человеком): от этого считают окна шаги
-- конвейера (суть, оба вызова «Карточки»); NULL: решённое до «Отбора», окна от заведения сигнала.
ALTER TABLE signals ADD COLUMN IF NOT EXISTS accepted_at TIMESTAMPTZ;
ALTER TABLE signals ALTER COLUMN maturity DROP NOT NULL;
-- Поля материала выпуска (#162, ADR 0006): живут на сигнале, у статьи ленты на её сигнале ленты. Подпись выпуска
-- (пусто: подпись по типу события), «Гипотеза для Компании» (кто поставил: card_set_by->>'hypothesis', agent или human;
-- когда и почта человека), выбор картинки (placeholder: заглушка темы вместо своей; пусто: своя). Заголовок и суть
-- правятся записью журнала ОС (corrected_title, corrected_thesis), как у находок радара.
ALTER TABLE signals ADD COLUMN IF NOT EXISTS issue_label TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS hypothesis TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS hypothesis_set_at TIMESTAMPTZ;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS hypothesis_author TEXT;
ALTER TABLE signals ADD COLUMN IF NOT EXISTS issue_picture TEXT;
ALTER TABLE signal_evidence ADD COLUMN IF NOT EXISTS title_ru TEXT;
ALTER TABLE signal_evidence ADD COLUMN IF NOT EXISTS summary_ru TEXT;
ALTER TABLE signal_feedback_events ALTER COLUMN article_id DROP NOT NULL;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS signal_id BIGINT REFERENCES signals(id) ON DELETE CASCADE;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS signal_evidence_id BIGINT REFERENCES signal_evidence(id) ON DELETE SET NULL;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS signal_title TEXT;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS verdict TEXT;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS reason TEXT;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS corrected_title TEXT;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS corrected_thesis TEXT;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS duplicate_of_signal_id BIGINT REFERENCES signals(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_signal_feedback_signal_created ON signal_feedback_events(signal_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_feedback_url_created ON signal_feedback_events(source_url, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_feedback_verdict_created ON signal_feedback_events(verdict, created_at DESC);
INSERT INTO signal_agent_memory
  (memory_key, memory_type, subject, status, score, facts_json, last_seen_at, created_at, updated_at)
SELECT memory_key, memory_type, subject, status, score, facts_json, last_seen_at, created_at, updated_at
FROM agent_memory
WHERE memory_type LIKE 'signal\_%' ESCAPE '\'
ON CONFLICT (memory_key) DO UPDATE SET
  memory_type = EXCLUDED.memory_type,
  subject = EXCLUDED.subject,
  status = EXCLUDED.status,
  score = EXCLUDED.score,
  facts_json = EXCLUDED.facts_json,
  last_seen_at = EXCLUDED.last_seen_at,
  updated_at = now();
DELETE FROM agent_memory WHERE memory_type LIKE 'signal\_%' ESCAPE '\';
ALTER TABLE users ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'user';
ALTER TABLE article_scores ADD COLUMN IF NOT EXISTS model TEXT;
ALTER TABLE tags ADD COLUMN IF NOT EXISTS name_en TEXT;
ALTER TABLE tags ADD COLUMN IF NOT EXISTS keywords_en_json JSONB;
ALTER TABLE article_tags ADD COLUMN IF NOT EXISTS model TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS update_frequency TEXT;
ALTER TABLE article_cards ADD COLUMN IF NOT EXISTS relevant BOOLEAN;
ALTER TABLE article_cards ADD COLUMN IF NOT EXISTS relevance_reason TEXT;
ALTER TABLE article_cards ADD COLUMN IF NOT EXISTS relevance_model TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS text_truncated BOOLEAN DEFAULT FALSE;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS full_text_fetched_at TIMESTAMPTZ;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS full_text_status TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS full_text_error TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS extraction_method TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS image_url TEXT;
-- Мягкое удаление: recheck в режиме --mark помечает нерелевантные сюда (не удаляя
-- физически), затем разовый recheck-purge удаляет помеченные (или recheck-unmark вернёт).
ALTER TABLE articles ADD COLUMN IF NOT EXISTS pending_deletion BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS deletion_reason TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS marked_for_deletion_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS idx_articles_pending_deletion ON articles(pending_deletion) WHERE pending_deletion;

-- =========================================================================
-- url_key: тождество статьи по адресу (13.09)
-- =========================================================================
-- Уникальность держалась на СЫРОМ url, и один материал заводился по нескольку раз:
-- замер прода 13.09, за 90 дней 940 лишних статей, три причины поимённо:
--   ?from=main_lines_11 против ?from=newsfeed (РБК): query-хвосты
--   http:// против https://            (Ростех): схема
--   /topics/x против /topics/x/        (Wood Mackenzie): хвостовой слэш
-- Каждая копия проходила полный ИИ-конвейер заново и занимала отдельную карточку:
-- ровно то, на что жаловался заказчик 08.09 («все 4 новости об одном»).
-- Ключ = host+path без схемы, www и слэша + значимый query (normalize.url_key).
-- 25.09: query сначала срезался целиком и склеил все статьи сайтов, где номер статьи
-- живёт в query (Минэнерго ?news-item=, EIA ?id=, Лукойл ?rid=, Новатэк ?id_4=).
-- Теперь срезаются только трекинговые параметры: тот же список, что в Python.
ALTER TABLE articles ADD COLUMN IF NOT EXISTS url_key TEXT;

-- Бэкфилл: считаем тем же правилом, что и Python-функция (тест сверяет до символа).
UPDATE articles
SET url_key = rtrim(regexp_replace(regexp_replace(lower(regexp_replace(url, '^\s+|\s+$', '', 'g')), '^https?://(www\.)?', ''), '[?#].*$', ''), '/')
    || COALESCE('?' || (
         SELECT string_agg(p, '&' ORDER BY p COLLATE "C")
         FROM regexp_split_to_table(
                substring(split_part(lower(regexp_replace(url, '^\s+|\s+$', '', 'g')), '#', 1) from '\?(.*)$'), '&') AS p
         WHERE p <> ''
           AND split_part(p, '=', 1) NOT IN ('from', 'ysclid', 'yclid', 'ymclid', 'fbclid', 'gclid',
                                             'igshid', '_openstat', 'mc_cid', 'mc_eid')
           AND split_part(p, '=', 1) NOT LIKE 'utm\_%'
           AND split_part(p, '=', 1) NOT LIKE 'gaa\_%'
       ), '')
WHERE url_key IS NULL;

-- Схлопывание УЖЕ накопленных дублей: оставляем самую полную копию (длиннее тело,
-- при равенстве: раньше пришедшую), остальные прячем через существующий мягкий
-- механизм pending_deletion. НЕ удаляем: вместе со статьёй ушла бы история ИИ-затрат.
UPDATE articles a
SET pending_deletion = TRUE
FROM (
  SELECT id FROM (
    SELECT id, row_number() OVER (
             PARTITION BY url_key
             ORDER BY length(COALESCE(raw_text,'')) DESC, id
           ) AS rn
    FROM articles WHERE url_key IS NOT NULL AND NOT pending_deletion
  ) t WHERE rn > 1
) dup
WHERE a.id = dup.id AND NOT a.pending_deletion;

-- Уникальность ЧАСТИЧНАЯ: скрытые копии не мешают, а новая вставка с тем же ключом
-- отбивается. ON CONFLICT в insert_article целится ровно в этот индекс.
CREATE UNIQUE INDEX IF NOT EXISTS idx_articles_url_key
  ON articles(url_key) WHERE url_key IS NOT NULL AND NOT pending_deletion;
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS queue_name TEXT NOT NULL DEFAULT 'default';
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS user_id BIGINT;
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS max_attempts INTEGER NOT NULL DEFAULT 3;
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS run_after TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS execution_region TEXT NOT NULL DEFAULT 'ru';
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS capability TEXT;
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS claimed_by TEXT;
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS lease_token_hash TEXT;
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ;
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS last_heartbeat_at TIMESTAMPTZ;
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS ai_started_at TIMESTAMPTZ;
ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS agent_run_id BIGINT;
ALTER TABLE agent_actions ADD COLUMN IF NOT EXISTS run_id BIGINT;
DO $$
BEGIN
  ALTER TABLE background_jobs
    ADD CONSTRAINT background_jobs_agent_run_id_fkey
    FOREIGN KEY (agent_run_id) REFERENCES agent_runs(id) ON DELETE SET NULL;
EXCEPTION
  WHEN duplicate_object THEN NULL;
END $$;
DO $$
BEGIN
  ALTER TABLE agent_actions
    ADD CONSTRAINT agent_actions_run_id_fkey
    FOREIGN KEY (run_id) REFERENCES agent_runs(id) ON DELETE SET NULL;
EXCEPTION
  WHEN duplicate_object THEN NULL;
END $$;
CREATE INDEX IF NOT EXISTS idx_background_jobs_agent_run_created ON background_jobs(agent_run_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_actions_run_created ON agent_actions(run_id, created_at DESC);
UPDATE background_jobs bj
SET user_id = u.id
FROM users u
WHERE bj.user_id IS NULL
  AND bj.payload_json ? 'user_id'
  AND (bj.payload_json->>'user_id') ~ '^[0-9]+$'
  AND u.id = (bj.payload_json->>'user_id')::BIGINT;
UPDATE background_jobs bj
SET user_id = NULL
WHERE bj.user_id IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM users u WHERE u.id = bj.user_id);
DO $$
BEGIN
  ALTER TABLE background_jobs
    ADD CONSTRAINT background_jobs_user_id_fkey
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL;
EXCEPTION
  WHEN duplicate_object THEN NULL;
END $$;
CREATE INDEX IF NOT EXISTS idx_background_jobs_external_ready ON background_jobs(execution_region, queue_name, status, run_after, created_at);
CREATE INDEX IF NOT EXISTS idx_background_jobs_lease_expires ON background_jobs(status, lease_expires_at);
CREATE INDEX IF NOT EXISTS idx_background_jobs_user_created ON background_jobs(user_id, created_at DESC);
-- Потребители внешних очередей: контейнеры NL (23.09, контракт версий, contract.py):
-- какую сборку и номер контракта каждый сообщил при последнем claim. 18.09 и 21.09
-- «пересобран ли NL» выясняли по косвенным полям; теперь расхождение: тревога сторожа.
CREATE TABLE IF NOT EXISTS external_worker_consumers (
  consumer       TEXT PRIMARY KEY,           -- EXTERNAL_WORKER_ID без #потока
  queues         TEXT[] NOT NULL DEFAULT '{}',
  build          TEXT,                       -- git SHA образа; NULL: сборка до контракта
  contract       INTEGER,                    -- NULL: воркер номер не прислал
  first_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Идемпотентность биллинга AI (баг H1/T2): один (job_id, article_id, stage): одна строка.
-- Повторное применение результата задачи (ретрай/переотдача воркера) НЕ двоит ai_processing_runs
-- → нет двойного счёта OpenAI. NULL job_id (локальный путь) и NULL article_id (дайджест) не
-- дедуплицируются (NULL-ы различны в UNIQUE): вставляются как раньше.
ALTER TABLE ai_processing_runs ADD COLUMN IF NOT EXISTS job_id BIGINT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_runs_job_article_stage ON ai_processing_runs(job_id, article_id, stage);

-- =========================================================================
-- Загруженные документы (фича «приём файлов»)
-- =========================================================================
-- ДОКУМЕНТ: НЕ СТАТЬЯ, и это главное решение здесь. У документа нет источника,
-- нет URL и нет даты публикации в ленте. Положить его в articles через синтетический
-- источник значило бы отдать его 44 запросам репозитория по articles: дозагрузка
-- полного текста пошла бы качать несуществующий адрес, гейт релевантности мог бы
-- тихо скрыть документ пользователя, дедуп и массовые скрытия захватили бы его заодно.
CREATE TABLE IF NOT EXISTS documents (
  id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  owner_user_id     BIGINT NOT NULL REFERENCES users(id),
  filename          TEXT NOT NULL,            -- исходное имя, ТОЛЬКО для показа
  storage_path      TEXT NOT NULL,            -- путь на общем томе, имя генерируется
  kind              TEXT NOT NULL,            -- pdf / pptx / docx, определён по сигнатуре
  size_bytes        BIGINT NOT NULL,
  content_sha256    TEXT NOT NULL,            -- дедуп повторной загрузки в пределах владельца
  anchor_unit       TEXT,                     -- страница / слайд / блок
  anchor_count      INTEGER,
  text_chars        INTEGER,
  status            TEXT NOT NULL DEFAULT 'uploaded',  -- uploaded / parsed / processing / ready / failed
  error_message     TEXT,
  -- Аттестация: ответственность за класс материала на загрузившем. Штампуется НА КАЖДУЮ
  -- загрузку, а не разово в профиле: флаг в профиле, поставленный в марте, к ноябрьской
  -- загрузке отношения не имеет и ничего не доказывает.
  attested_at       TIMESTAMPTZ NOT NULL,
  attestation_text  TEXT NOT NULL,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_documents_owner_created ON documents(owner_user_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_owner_sha ON documents(owner_user_id, content_sha256);

-- Текст по якорям. Отдельной таблицей, а не JSON в documents: по ней ищет проверяльщик
-- фактов: «есть ли это число на той странице, на которую сослалась модель».
CREATE TABLE IF NOT EXISTS document_anchors (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  document_id   BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  number        INTEGER NOT NULL,
  text          TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_document_anchors_doc_number ON document_anchors(document_id, number);

-- Карточка документа. Зеркало пары articles / article_cards.
CREATE TABLE IF NOT EXISTS document_cards (
  document_id     BIGINT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
  doc_type        TEXT,      -- отчёт / презентация / статья / КП / иное
  publisher       TEXT,
  doc_date        TEXT,      -- как в документе, строкой: датой бывает «II квартал 2025»
  date_source     TEXT,      -- документ / имя файла / нет: чему доверять (тикет #50)
  language        TEXT,
  essence         TEXT,      -- СУТЬ: что это за документ и зачем
  summary_json    JSONB,     -- СВОДКА: пункты по разделам
  claims_json     JSONB,     -- заявления документа, не подтверждённые фактами
  model           TEXT,
  generated_at    TIMESTAMPTZ
);

-- Извлечённые числа. verified проставляет КОД, сверяя значение с текстом якоря,
-- а не модель о себе. Неподтверждённый факт хранится и показывается с пометкой.
-- Дата документа часто есть только в НАЗВАНИИ файла: на проде 13.09 два документа
-- из четырёх получили «дата: не указано» при дате в имени. Пометка обязательна:
-- название мог поменять кто угодно, и это менее надёжно, чем дата из текста.
ALTER TABLE document_cards ADD COLUMN IF NOT EXISTS date_source TEXT;

CREATE TABLE IF NOT EXISTS document_facts (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  document_id   BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  value         TEXT NOT NULL,
  unit          TEXT,
  context       TEXT,        -- на языке оригинала: иначе сверка с текстом якоря не сойдётся
  anchor        INTEGER,
  verified      BOOLEAN NOT NULL DEFAULT FALSE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_document_facts_doc ON document_facts(document_id);

-- Учёт расходов на разбор документов. ai_processing_runs привязана к статье внешним
-- ключом, и дедуп биллинга держится на UNIQUE (job_id, article_id, stage). Для документа
-- article_id пуст, а NULL-ы в UNIQUE не конфликтуют: значит существующий индекс защиты
-- НЕ даёт, и повторное применение результата удвоило бы счёт (баг H1/T2 заново).
-- Поэтому отдельная колонка и СВОЙ ЧАСТИЧНЫЙ уникальный индекс для строк по документам.
-- Существующий индекс по статьям НЕ трогаем: он корректен для своих строк, а лишний
-- DROP на проде ночью: риск без выигрыша.
ALTER TABLE ai_processing_runs ADD COLUMN IF NOT EXISTS document_id BIGINT REFERENCES documents(id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_runs_job_document_stage
  ON ai_processing_runs(job_id, document_id, stage) WHERE document_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_ai_runs_document_id ON ai_processing_runs(document_id);

-- Учёт расходов агента «Карточка сигнала» (#96): строка на (задача, сигнал, стадия). Статьи у
-- вызова нет, как у документов, свой частичный уникальный индекс: повторное применение итога
-- той же задачи не удваивает счёт.
ALTER TABLE ai_processing_runs ADD COLUMN IF NOT EXISTS signal_id BIGINT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_runs_job_signal_stage
  ON ai_processing_runs(job_id, signal_id, stage) WHERE signal_id IS NOT NULL;

-- Проверка «Отбора» на реальных данных (#134, спека #128): статьи ленты последних недель, решённые гейтом, проходят
-- «Отбор», решения пишутся сюда, рядом, а не в сигнал: витрины, лента и шаги дальше «Отбора» их не видят. Строка на
-- статью. Переключение (otbor-switch) переносит решение в сигнал статьи и ставит switched_at. trigger: пометка
-- запуска (shadow).
CREATE TABLE IF NOT EXISTS otbor_shadow_decisions (
  id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  article_id     BIGINT NOT NULL UNIQUE REFERENCES articles(id) ON DELETE CASCADE,
  trigger        TEXT NOT NULL,
  decision       TEXT,                 -- accept / reject; NULL: решения нет, сбой
  values_json    JSONB,                -- проверенные поля «Отбора», как их пишет сигнал (otbor_answer.outcome)
  disputed       TEXT,                 -- пометка «спорное»: почему
  failure        TEXT,                 -- technical / invalid_answer, пока решения нет
  failure_reason TEXT,
  decision_log   JSONB NOT NULL DEFAULT '[]'::jsonb,
  recipe         JSONB NOT NULL,       -- инструкция, справочники, модель, задача, время, пометка запуска
  gate_relevant  BOOLEAN,              -- решение гейта статьи на момент записи
  switched_at    TIMESTAMPTZ,          -- перенесено в сигнал
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Решения «Отбора» по находкам пробного прогона широкого поиска (#138), в той же таблице: у строки статья или находка
-- (signal_id), одно из двух. Перенос в витрины строки находок не берёт (его запросы идут от статьи).
ALTER TABLE otbor_shadow_decisions ALTER COLUMN article_id DROP NOT NULL;
ALTER TABLE otbor_shadow_decisions ADD COLUMN IF NOT EXISTS signal_id BIGINT REFERENCES signals(id) ON DELETE CASCADE;
CREATE UNIQUE INDEX IF NOT EXISTS idx_otbor_shadow_signal ON otbor_shadow_decisions(signal_id) WHERE signal_id IS NOT NULL;
DO $$ BEGIN
  ALTER TABLE otbor_shadow_decisions ADD CONSTRAINT otbor_shadow_one_publication
    CHECK ((article_id IS NULL) <> (signal_id IS NULL));
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- Контур ОС (#188): одна форма ОС у любой карточки обеих витрин. applied: явные действия отметки применены сразу
-- (отметка администратора, правка материала с экранов «Дайджест» и «Материалы»): её правки заголовка и сути лежат поверх
-- текста модели. FALSE: отметка участника без прав администратора: записана и видна блоком, карточку не меняет.
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS applied BOOLEAN NOT NULL DEFAULT TRUE;
-- «Убрано людьми» (#188): администратор убрал карточку оценкой «Не релевантно». Прежнее решение «Отбора» (его
-- возвращает «вернуть»), кто, когда и почему; NULL: людьми не убрана.
ALTER TABLE signals ADD COLUMN IF NOT EXISTS human_removal JSONB;

-- Контур ОС (#189, спека #187): журнал ОС, недельный срез, разбор ОС, настройки контура. Отметки остаются в журнале
-- отметок (signal_feedback_events); действия по ним: новая сущность «действие ОС».
-- Недельный срез: окно отметок с прошлого среза, задача разбора ОС и итог. week_start: понедельник недели по Москве у
-- среза по расписанию (не дважды за неделю). Строка seed: начало окна первого среза (выкат #188).
CREATE TABLE IF NOT EXISTS feedback_slices (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  trigger       TEXT NOT NULL,                 -- schedule / manual / seed
  status        TEXT NOT NULL,                 -- running / done / postponed / failed
  window_from   TIMESTAMPTZ NOT NULL,
  window_to     TIMESTAMPTZ NOT NULL,
  week_start    DATE,
  job_id        BIGINT REFERENCES background_jobs(id) ON DELETE SET NULL,
  signals       INTEGER NOT NULL DEFAULT 0,
  proposals     INTEGER NOT NULL DEFAULT 0,
  note          TEXT,
  author        TEXT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at   TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_feedback_slices_week ON feedback_slices(week_start) WHERE trigger = 'schedule';
CREATE INDEX IF NOT EXISTS idx_feedback_slices_created ON feedback_slices(created_at DESC);
-- Действие ОС: вид (immediate: явное действие администратора сразу; signal_proposal: предложение по сигналу; decision:
-- решение администратора; applied: применение системой; undo: отмена; sample_task: задача выборки), статус (done,
-- pending, approved, dismissed, applied, undone, stale), основание (номера отметок), цитата, агенты, что
-- сделано или предложено и прежнее состояние для отмены (details), автор и время. parent_id: путь действия.
CREATE TABLE IF NOT EXISTS feedback_actions (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind          TEXT NOT NULL,
  status        TEXT NOT NULL,
  signal_id     BIGINT REFERENCES signals(id) ON DELETE CASCADE,
  parent_id     BIGINT REFERENCES feedback_actions(id) ON DELETE CASCADE,
  slice_id      BIGINT REFERENCES feedback_slices(id) ON DELETE SET NULL,
  event_ids     BIGINT[] NOT NULL DEFAULT '{}',
  quote         TEXT,
  agents        TEXT[] NOT NULL DEFAULT '{}',
  details       JSONB NOT NULL DEFAULT '{}'::jsonb,
  author        TEXT,
  user_id       BIGINT REFERENCES users(id) ON DELETE SET NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_feedback_actions_created ON feedback_actions(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_feedback_actions_signal ON feedback_actions(signal_id, kind, status);
CREATE INDEX IF NOT EXISTS idx_feedback_actions_parent ON feedback_actions(parent_id);
CREATE INDEX IF NOT EXISTS idx_feedback_actions_events ON feedback_actions USING gin(event_ids);
-- Настройки контура ОС: строка на сохранение, действует последняя поверх умолчаний кода (feedback_settings.py).
CREATE TABLE IF NOT EXISTS feedback_settings (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  values_json   JSONB NOT NULL,
  author        TEXT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Отмена правки заголовка и сути из журнала ОС (#189): правка больше не ложится на карточку и в открытый выпуск;
-- закрытый выпуск по-прежнему берёт правки, какими они были до закрытия.
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS correction_undone_at TIMESTAMPTZ;
-- ОС v2: поле формы «Атрибуты сигнала» ({поле: значение}, пустое не пишется) и текст администратора, который идёт
-- подгонкой «Сути и перевода» (text_fit): на карточку ложится итог подгонки своей записью (вид text_fit), а не сам текст
-- отметки. Ждущие модели части отметки лежат в её строке «сразу» (details.pending): по ним частичный индекс.
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS attributes_json JSONB;
ALTER TABLE signal_feedback_events ADD COLUMN IF NOT EXISTS text_fit BOOLEAN NOT NULL DEFAULT FALSE;
CREATE INDEX IF NOT EXISTS idx_feedback_actions_pending ON feedback_actions(signal_id)
  WHERE kind = 'immediate' AND details ? 'pending';
-- Пары «одно ли событие» от людей (#189): отмена склейки из журнала ОС пишет пару «не одно событие» для «Дедупа» (эталон
-- его автопроверки). Строки не правятся: последняя по паре действует.
CREATE TABLE IF NOT EXISTS signal_event_pairs (
  id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  signal_id        BIGINT NOT NULL REFERENCES signals(id) ON DELETE CASCADE,
  other_signal_id  BIGINT NOT NULL REFERENCES signals(id) ON DELETE CASCADE,
  same_event       BOOLEAN NOT NULL,
  source           TEXT NOT NULL,                -- undo_merge
  action_id        BIGINT REFERENCES feedback_actions(id) ON DELETE SET NULL,
  author           TEXT,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_signal_event_pairs_signal ON signal_event_pairs(signal_id);
CREATE INDEX IF NOT EXISTS idx_signal_event_pairs_other ON signal_event_pairs(other_signal_id);
-- Правила эксперта и автопроверка (#190, спека #187, ADR 0007): надстройка в базе поверх инструкций агентов в коде.
-- Правило не правится: уточнение и сведение заводят новое правило, а прежние уходят из набора новой версией. category:
-- business / technology, NULL: любая; topic: тема поиска радара (только у поиска). Основание: отметки и цитата,
-- предложение журнала ОС; кто согласовал.
CREATE TABLE IF NOT EXISTS expert_rules (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  agent         TEXT NOT NULL,
  step          TEXT NOT NULL,
  category      TEXT,
  topic         TEXT,
  text          TEXT NOT NULL,
  replaces      BIGINT[] NOT NULL DEFAULT '{}',
  event_ids     BIGINT[] NOT NULL DEFAULT '{}',
  quote         TEXT,
  action_id     BIGINT REFERENCES feedback_actions(id) ON DELETE SET NULL,
  approved_by   TEXT,
  user_id       BIGINT REFERENCES users(id) ON DELETE SET NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Версия набора правил агента: состав номерами правил; previous_id: версия, которая действовала до неё (откат делает
-- действующей её). Действующая у агента одна (current); нет действующей: версия 0, правил нет.
CREATE TABLE IF NOT EXISTS expert_rule_sets (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  agent         TEXT NOT NULL,
  version       INTEGER NOT NULL,
  rule_ids      BIGINT[] NOT NULL DEFAULT '{}',
  previous_id   BIGINT REFERENCES expert_rule_sets(id),
  current       BOOLEAN NOT NULL DEFAULT FALSE,
  action_id     BIGINT REFERENCES feedback_actions(id) ON DELETE SET NULL,
  author        TEXT,
  user_id       BIGINT REFERENCES users(id) ON DELETE SET NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (agent, version)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_expert_rule_sets_current ON expert_rule_sets(agent) WHERE current;
-- Прогон автопроверки: правило предложения на эталоне ОС (mode rule) или весь набор агента против голой инструкции
-- (mode set, первый понедельник месяца). Счёт к эталону, от эталона, без изменений; строки, «было / стало» и сверка
-- поиска с ТОП-списком в details.
CREATE TABLE IF NOT EXISTS rule_checks (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  action_id     BIGINT REFERENCES feedback_actions(id) ON DELETE CASCADE,
  mode          TEXT NOT NULL,
  agent         TEXT NOT NULL,
  status        TEXT NOT NULL,
  job_id        BIGINT REFERENCES background_jobs(id) ON DELETE SET NULL,
  row_count     INTEGER NOT NULL DEFAULT 0,
  toward        INTEGER NOT NULL DEFAULT 0,
  away          INTEGER NOT NULL DEFAULT 0,
  unchanged     INTEGER NOT NULL DEFAULT 0,
  advice        TEXT,
  note          TEXT,
  details       JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_rule_checks_action ON rule_checks(action_id, id DESC);
-- Рецепт вызова у записи расхода: версия набора правил эксперта там, где у решения рецепта нет («Суть и перевод»,
-- «Дедуп», поиск радара, автопроверка).
ALTER TABLE ai_processing_runs ADD COLUMN IF NOT EXISTS recipe JSONB;

-- Недельный список правил агентов (ОС v2). Разметка сигнала: по каждой отметке агент ОС размечает карточку целиком (все
-- её отметки за 30 дней и отклики потребителя): какой агент ошибся, на каком шаге, в чём и как надо. Строка на карточку,
-- новая отметка заменяет разметку. wanted_event_id: последняя отметка, по которой разметка нужна; done_event_id: по
-- какую отметку сделана действующая; attempts: задач за wanted_event_id (две, дальше ждёт следующей отметки).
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
-- Отклонённый смысл правила: «Отклонить» у предложения правила запоминает его навсегда (агент, шаг, текст, основание);
-- недельное сведение получает его как «не предлагать». «Вернуть в предложения» снимает его и заводит предложение снова.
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
-- Итог недельного сведения у среза: кандидаты, отклонённые агентом ОС и кодом, с причиной; сколько разметок взято.
ALTER TABLE feedback_slices ADD COLUMN IF NOT EXISTS details JSONB NOT NULL DEFAULT '{}'::jsonb;
-- Сторож решений агента: день по Москве, когда он смотрел (раз в сутки), и что увидел по агентам (решений в окнах,
-- доли, почему молчал). Тревоги: строки журнала ОС watch_alarm.
CREATE TABLE IF NOT EXISTS agent_watch_runs (
  day         DATE PRIMARY KEY,
  details     JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- =========================================================================
-- Обмен с потребителем выпуска (#198, спека #197; формат: docs/exchange-format.md)
-- =========================================================================
-- Пакеты для потребителя: номер из последовательности под замком сборки (exchange_store.lock), вид (release: выпуск
-- месяца, addition: дозагрузка), месяц выпуска, отпечаток содержимого, файл конверта ровно таким, каким его отдаёт
-- точка обмена, состав (номера карточек), что сборка пропустила и почему, кто собрал, когда собран и когда его забрали
-- в первый и в последний раз. Пакеты не удаляются и не меняются (триггер ниже), у выпуска месяц уникален. На живой
-- базе: scripts/exchange/exchange-before-deploy.sql до выката кода, без init-db.
CREATE SEQUENCE IF NOT EXISTS exchange_package_numbers;
CREATE TABLE IF NOT EXISTS exchange_packages (
  number               BIGINT PRIMARY KEY,
  kind                 TEXT NOT NULL,
  month                TEXT,
  content_fingerprint  TEXT NOT NULL,
  envelope             BYTEA NOT NULL,
  signal_ids           BIGINT[] NOT NULL DEFAULT '{}',
  details              JSONB NOT NULL DEFAULT '{}'::jsonb,
  built_by             TEXT,
  built_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  first_taken_at       TIMESTAMPTZ,
  last_taken_at        TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_exchange_packages_release_month ON exchange_packages(month)
  WHERE kind = 'release';
CREATE OR REPLACE FUNCTION exchange_packages_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'пакет обмена № % не удаляется', OLD.number;
  END IF;
  IF (NEW.number, NEW.kind, NEW.month, NEW.content_fingerprint, NEW.envelope, NEW.signal_ids, NEW.details,
      NEW.built_by, NEW.built_at)
     IS DISTINCT FROM (OLD.number, OLD.kind, OLD.month, OLD.content_fingerprint, OLD.envelope, OLD.signal_ids,
                       OLD.details, OLD.built_by, OLD.built_at) THEN
    RAISE EXCEPTION 'пакет обмена № % не меняется: меняются только отметки выдачи', OLD.number;
  END IF;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS exchange_packages_immutable ON exchange_packages;
CREATE TRIGGER exchange_packages_immutable BEFORE UPDATE OR DELETE ON exchange_packages
  FOR EACH ROW EXECUTE FUNCTION exchange_packages_immutable();
-- Журнал отправленного: строка на сигнал, ушедший потребителю (без внешнего ключа на signals: журнал помнит
-- отправленное, даже если сигнал потом удалят). Первый пакет и месяц выпуска, с которым сигнал ушёл впервые;
-- последний пакет и отпечаток последней отправленной карточки; когда платформа увидела этот отпечаток (дата обновления
-- карточки в пакете); состояние у потребителя (колонки состояния ниже, #200).
CREATE TABLE IF NOT EXISTS exchange_sent_signals (
  signal_id            BIGINT PRIMARY KEY,
  first_package        BIGINT NOT NULL REFERENCES exchange_packages(number),
  last_package         BIGINT NOT NULL REFERENCES exchange_packages(number),
  month                TEXT NOT NULL,
  card_fingerprint     TEXT NOT NULL,
  fingerprint_seen_at  TIMESTAMPTZ NOT NULL,
  state                TEXT NOT NULL DEFAULT 'active',
  created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Обновления, квитанции и отклики потребителя (#200, спека #197). На живой базе:
-- scripts/exchange/exchange-updates-before-deploy.sql до выката кода, без init-db.
-- Квитанция потребителя на пакет: итог (accepted, already, rejected), его ответ одной строкой и когда она пришла.
-- Пишется один раз (другая квитанция на тот же пакет: 409); триггер неизменности пакета эти поля не сравнивает.
ALTER TABLE exchange_packages ADD COLUMN IF NOT EXISTS receipt_outcome TEXT;
ALTER TABLE exchange_packages ADD COLUMN IF NOT EXISTS receipt_message TEXT;
ALTER TABLE exchange_packages ADD COLUMN IF NOT EXISTS receipt_at TIMESTAMPTZ;
-- Состояние сигнала у потребителя: active (действует), removed (снят), merged (ушёл склейкой в merged_into), unmerged
-- (расклеен на платформе, у потребителя склеен с merged_into). Пакет и момент последней смены состояния.
ALTER TABLE exchange_sent_signals ADD COLUMN IF NOT EXISTS merged_into BIGINT;
ALTER TABLE exchange_sent_signals ADD COLUMN IF NOT EXISTS state_package BIGINT REFERENCES exchange_packages(number);
ALTER TABLE exchange_sent_signals ADD COLUMN IF NOT EXISTS state_at TIMESTAMPTZ;
-- Запуски обновления: шаг раз в сутки (schedule) и «Собрать обновление сейчас» (manual); пакет, если что-то изменилось,
-- и итог словами. Шаг идёт раз за сутки по Москве.
CREATE TABLE IF NOT EXISTS exchange_update_runs (
  id              BIGSERIAL PRIMARY KEY,
  trigger         TEXT NOT NULL,
  package_number  BIGINT REFERENCES exchange_packages(number),
  author          TEXT,
  note            TEXT,
  started_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_exchange_update_runs_started ON exchange_update_runs(started_at);
-- Пакеты откликов потребителя: номер его счёта, отпечаток содержимого (повтор с тем же: «уже было»), метка источника,
-- отпечаток ключа подписи, число откликов, ответ платформы, когда принят, когда пришёл последний повтор и сколько их.
CREATE TABLE IF NOT EXISTS exchange_reaction_packages (
  number               BIGINT PRIMARY KEY,
  content_fingerprint  TEXT NOT NULL,
  source               TEXT NOT NULL,
  signer               TEXT NOT NULL,
  reactions            INTEGER NOT NULL,
  answer               TEXT NOT NULL,
  received_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_received_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  repeats              INTEGER NOT NULL DEFAULT 0
);
-- Отклики: своя таблица, не журнал отметок ОС. Номер сигнала, как пришёл (счёт идёт по корню склейки при чтении), вид,
-- поставлен или снят, день по Москве, метка источника, когда принят.
CREATE TABLE IF NOT EXISTS exchange_reactions (
  id              BIGSERIAL PRIMARY KEY,
  package_number  BIGINT NOT NULL REFERENCES exchange_reaction_packages(number),
  position        INTEGER NOT NULL,
  signal_id       BIGINT NOT NULL,
  reaction        TEXT NOT NULL,
  placed          BOOLEAN NOT NULL,
  day             DATE NOT NULL,
  source          TEXT NOT NULL,
  accepted_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (package_number, position)
);
CREATE INDEX IF NOT EXISTS idx_exchange_reactions_signal ON exchange_reactions(signal_id);
CREATE INDEX IF NOT EXISTS idx_exchange_reactions_accepted ON exchange_reactions(accepted_at);
-- Отказы точки обмена: пакет откликов или квитанция, которые точка не приняла, с причиной (не длиннее 500 знаков);
-- повтор того же отказа считается попыткой: непринятое потребитель шлёт каждым проходом. Для вкладки «Журнал обмена».
CREATE TABLE IF NOT EXISTS exchange_point_refusals (
  id        BIGSERIAL PRIMARY KEY,
  kind      TEXT NOT NULL,
  number    BIGINT NOT NULL,
  reason    TEXT NOT NULL,
  attempts  INTEGER NOT NULL DEFAULT 1,
  first_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (kind, number, reason)
);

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
