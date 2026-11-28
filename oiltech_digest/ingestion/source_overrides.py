"""Применение реестра оверрайдов источников (данные в source_overrides_registry.py).

Зачем: для части сайтов нужен парсинг через headless Chromium (`parse_strategy='playwright'`),
конкретный URL раздела новостей (`listing_url`) или селекторы, которых нет в Excel-сидере. Чтобы
эта настройка была воспроизводимой (переживала пересоздание БД, а не жила только в проде через
ручной SQL), она лежит в реестре и применяется здесь идемпотентно после seed.

Применение: `python -m oiltech_digest.cli apply-source-overrides`
(в Docker вызывается в bootstrap после seed-sources).

При смене стратегии/листинга сбрасываем request-состояние
(`last_listing_hash`, `last_seen_*`), иначе первый playwright-парс коротит на
старом хэше от прежней (request) попытки и добавляет 0.
"""

from __future__ import annotations

import logging

from oiltech_digest.db.connection import get_connection
# Реестр (данные) в своём модуле. apply_overrides читает имя SOURCE_OVERRIDES этого модуля: подменять в тестах
# надо source_overrides.SOURCE_OVERRIDES, подмена в source_overrides_registry сюда не дойдёт.
from oiltech_digest.ingestion.source_overrides_registry import SOURCE_OVERRIDES

logger = logging.getLogger(__name__)


def apply_overrides() -> dict:
    """Идемпотентно применить оверрайды. Меняет строку только если что-то реально
    изменилось, и тогда же сбрасывает request-состояние. Возвращает статистику.

    Выбор строки идёт по паре `(name, source_type)`: естественному ключу таблицы
    (`idx_sources_name_type`), а не по одному имени: одно издание живёт двумя строками
    (сайт + telegram-канал) под общим именем. Поиск по одному `name` с `fetchone()`
    отдавал строку на усмотрение плана запроса: на seq scan оверрайд ложился на
    выключенный telegram-двойник, и `changed=1` означал «починен не тот источник».

    Неоднозначность (имя без `source_type` совпало с несколькими строками): это ОТКАЗ
    с именем в отчёте, а не выбор наугад: молча испорченный второй источник дороже
    непримененного оверрайда.
    """
    changed = 0
    unchanged = 0
    not_found = 0
    ambiguous = 0
    missing_names: list[str] = []
    ambiguous_names: list[str] = []
    with get_connection() as conn:
        for name, fields in SOURCE_OVERRIDES.items():
            new_strategy = fields["parse_strategy"]
            new_listing = fields.get("listing_url")
            new_rss = fields.get("rss_url")
            new_url = fields.get("url")
            new_region = fields.get("network_region")
            new_selector = fields.get("listing_selector")
            # Эти два оверрайд раньше НЕ умел: прописанные в реестре, они молча
            # никуда не доезжали. Именно их не хватает JPT, чтобы брать карточки
            # ленты, а не рубрики, и видеть дату публикации.
            new_link_selector = fields.get("article_link_selector")
            new_date_selector = fields.get("article_date_selector")
            # Порядок ленты (listing_cards.PAGE_ORDER): поле жило в базе и админке, но не
            # в реестре, как селекторы JPT до 13.09: прописанное, оно не доехало бы.
            new_listing_strategy = fields.get("listing_strategy")
            want_type = fields.get("source_type")
            select = ("SELECT id, parse_strategy, listing_url, rss_url, url, network_region, "
                      "source_type, listing_selector, article_link_selector, "
                      "article_date_selector, listing_strategy FROM sources WHERE name = %s")
            select_params: tuple = (name,)
            if want_type is not None:
                select += " AND source_type = %s"
                select_params += (want_type,)
            rows = conn.execute(select + " ORDER BY id", select_params).fetchall()
            if not rows:
                not_found += 1
                missing_names.append(name if want_type is None else f"{name} [{want_type}]")
                logger.warning("source override: источник %r (source_type=%r) не найден в БД",
                               name, want_type)
                continue
            if len(rows) > 1:
                # Сузить ключ может только сам реестр: угадывать здесь нечего.
                ambiguous += 1
                ambiguous_names.append(name)
                logger.error(
                    "source override: имя %r неоднозначно (совпало строк: %d — %s) — оверрайд "
                    "НЕ применён, добавьте source_type в запись реестра",
                    name, len(rows), ", ".join(f"id={r[0]} {r[6]}" for r in rows),
                )
                continue
            (source_id, cur_strategy, cur_listing, cur_rss, cur_url, cur_region, _,
             cur_selector, cur_link_selector, cur_date_selector, cur_listing_strategy) = rows[0]
            listing_changed = new_listing is not None and (cur_listing or "") != new_listing
            rss_changed = new_rss is not None and (cur_rss or "") != new_rss
            url_changed = new_url is not None and (cur_url or "") != new_url
            region_changed = new_region is not None and (cur_region or "auto") != new_region
            selector_changed = new_selector is not None and (cur_selector or "") != new_selector
            link_selector_changed = (new_link_selector is not None
                                     and (cur_link_selector or "") != new_link_selector)
            date_selector_changed = (new_date_selector is not None
                                     and (cur_date_selector or "") != new_date_selector)
            listing_strategy_changed = (new_listing_strategy is not None
                                        and (cur_listing_strategy or "") != new_listing_strategy)
            if (cur_strategy == new_strategy and not listing_changed and not rss_changed
                    and not url_changed and not region_changed and not selector_changed
                    and not link_selector_changed and not date_selector_changed
                    and not listing_strategy_changed):
                unchanged += 1
                continue

            sets = [
                "parse_strategy = %(strategy)s",
                "last_listing_hash = NULL",
                "last_seen_article_url = NULL",
                "last_seen_published_at = NULL",
                "updated_at = now()",
            ]
            params = {"id": source_id, "strategy": new_strategy}
            if new_listing is not None:
                sets.append("listing_url = %(listing_url)s")
                params["listing_url"] = new_listing
            if new_rss is not None:
                sets.append("rss_url = %(rss_url)s")
                params["rss_url"] = new_rss
            if new_url is not None:
                sets.append("url = %(url)s")
                params["url"] = new_url
            if new_region is not None:
                sets.append("network_region = %(network_region)s")
                params["network_region"] = new_region
            if new_selector is not None:
                sets.append("listing_selector = %(listing_selector)s")
                params["listing_selector"] = new_selector
            if new_link_selector is not None:
                sets.append("article_link_selector = %(article_link_selector)s")
                params["article_link_selector"] = new_link_selector
            if new_date_selector is not None:
                sets.append("article_date_selector = %(article_date_selector)s")
                params["article_date_selector"] = new_date_selector
            if new_listing_strategy is not None:
                sets.append("listing_strategy = %(listing_strategy)s")
                params["listing_strategy"] = new_listing_strategy
            conn.execute(f"UPDATE sources SET {', '.join(sets)} WHERE id = %(id)s", params)
            changed += 1
            logger.info("source override: %s → %s%s%s%s%s%s%s%s%s", name, new_strategy,
                        f" listing={new_listing}" if new_listing else "",
                        f" selector={new_selector}" if new_selector else "",
                        f" link_selector={new_link_selector}" if new_link_selector else "",
                        f" date_selector={new_date_selector}" if new_date_selector else "",
                        f" order={new_listing_strategy}" if new_listing_strategy else "",
                        f" rss={new_rss}" if new_rss else "",
                        f" url={new_url}" if new_url else "",
                        f" region={new_region}" if new_region else "")
        conn.commit()
    return {"changed": changed, "unchanged": unchanged, "not_found": not_found,
            "ambiguous": ambiguous, "missing_names": missing_names,
            "ambiguous_names": ambiguous_names}
