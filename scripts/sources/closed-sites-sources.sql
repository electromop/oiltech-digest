-- Закрытые сайты, которые открылись (честная подпись сбора и сбор с Mac): вернуть источники из архива и завести четыре
-- новых. Выполнить на живой базе ПОСЛЕ выката кода ядра, затем `apply-source-overrides`: настройки лент берутся из реестра.
-- Повторный запуск ничего не меняет. Дата начала сбора держит архив ленты: у частых лент две недели, у редких с октября; у
-- лент без дат её нет, иначе сбор каждый проход открывал бы старые статьи заново.
-- Откат: те же имена, archived_at = now(), enabled = FALSE; новые строки так же.
BEGIN;
WITH back(name, source_type, since) AS (VALUES
  ('Hart Energy', 'Media', DATE '2026-12-18'),
  ('CNPC', 'Company / NOC', '2026-12-18'),
  ('CNPC / 中国石油', 'RSS', '2026-12-18'),
  ('Halliburton', 'Company', '2026-10-01'),
  ('Baker Hughes', 'Company', '2026-10-01'),
  ('Weatherford', 'Company', '2026-10-01'),
  ('NOV', 'Company', '2026-10-01'),
  ('Subsea7', 'Company', '2026-10-01'),
  ('Saudi Aramco', 'Company / NOC', '2026-10-01'),
  ('QatarEnergy', 'Company / NOC', '2026-10-01'),
  ('S&P Global Commodity Insights', 'Analytics', '2026-10-01'),
  ('BCG Energy', 'Consulting / Strategy', '2026-10-01'),
  ('IOGP Safety', 'RSS', '2026-10-01'),
  ('Сколково Energy', 'Analytics', NULL),
  ('Deloitte Energy, Resources & Industrials', 'Consulting / Analytics', NULL)
)
UPDATE sources s SET archived_at = NULL, enabled = TRUE, collect_since = b.since, updated_at = now()
FROM back b WHERE s.name = b.name AND s.source_type = b.source_type AND s.archived_at IS NOT NULL
RETURNING s.id, s.name, s.collect_since::date;

-- Включён и раньше, но собирался с закрытого сайта.
UPDATE sources SET collect_since = '2026-12-18', updated_at = now()
WHERE name = 'PetroChina / 中国石油股份' AND collect_since IS DISTINCT FROM '2026-12-18' RETURNING id, name;

INSERT INTO sources (name, source_type, url, enabled, parse_strategy, category, priority, collect_since) VALUES
  ('Neftegaz.RU, журнал: нефтесервис', 'Journal', 'https://magazine.neftegaz.ru/articles/nefteservis/', TRUE, 'request', 'РФ | технические статьи', 1.0, NULL),
  ('Neftegaz.RU, журнал: бурение', 'Journal', 'https://magazine.neftegaz.ru/articles/burenie/', TRUE, 'request', 'РФ | технические статьи', 1.0, NULL),
  ('TotalEnergies USA', 'Company / Major', 'https://corporate.totalenergies.us/news', TRUE, 'request', 'Международные | новости компаний', 1.0, '2026-10-01'),
  ('JPT: The Way Ahead', 'Journal', 'https://jpt.spe.org/twa', TRUE, 'request', 'Международные', 1.0, NULL)
ON CONFLICT (name, source_type) DO NOTHING RETURNING id, name;
COMMIT;
