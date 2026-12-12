"""Monthly digest draft generation."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
import threading
import time
from collections import OrderedDict
from html import escape
from pathlib import Path
from datetime import UTC, datetime
from urllib.parse import urlparse
from xml.sax.saxutils import escape as xml_escape
from zipfile import ZIP_DEFLATED, ZipFile

from oiltech_digest import brand_fonts, config, feed_window, material_readiness, signal_scoring, summary_text
from oiltech_digest.config import EXPORTS_DIR
from oiltech_digest.db import repository
from oiltech_digest.ingestion.normalize import strip_emoji
from oiltech_digest.processing import digest_materials, digest_pdf
from oiltech_digest.processing.domain_glossary import enforce_glossary_text

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parent
EMAIL_TEMPLATE = "digest_email_template.html"
BRANDING_CONFIG = "digest_branding.json"
ASSETS_DIR = TEMPLATE_DIR / "assets"
HERO_ASSET = "oiltech_digest_hero_600x305.png"
HERO_ALT = "Нефтесервисный дайджест — технологии, рынок и возможности для бизнеса"


def _asset_bytes(name: str) -> bytes | None:
    path = ASSETS_DIR / name
    return path.read_bytes() if path.exists() else None


def _hero_data_uri() -> str:
    """Hero-баннер (600×305) как self-contained data-URI: работает и в email,
    и в PDF (Chromium рендерит из строки, без сервера), и оффлайн.

    Прежний баннер 600×360 нёс в верхней полосе логотип заказчика, его слоган и
    название подразделения. По требованию правообладателя (письмо 11.09.2026)
    полоса срезана: на ресурсе не должно быть корпоративной символики."""
    data = _asset_bytes(HERO_ASSET)
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii") if data else ""


def _branding_store_path() -> Path:
    """Куда ПИШЕМ брендинг.

    На сервере это общий том (`DIGEST_BRANDING_PATH`), видимый всем контейнерам:
    админка пишет, воркеры выгрузки читают то же самое. Без переменной: файл
    в пакете, как при локальной разработке.
    """
    configured = config.DIGEST_BRANDING_PATH
    return Path(configured) if configured else TEMPLATE_DIR / BRANDING_CONFIG


def _branding_read_path() -> Path | None:
    """Откуда ЧИТАЕМ: сначала общий том, иначе упакованный дефолт (первый запуск:
    том ещё пуст). None: нет ни того, ни другого, работаем на значениях по умолчанию."""
    store = _branding_store_path()
    if store.exists():
        return store
    packaged = TEMPLATE_DIR / BRANDING_CONFIG
    return packaged if packaged.exists() else None


def _load_digest_branding() -> dict:
    defaults = {
        "header": {
            "brand_text": "НЕФТЕСЕРВИСНЫЙ ДАЙДЖЕСТ",
            "brand_suffix": "",
            "department_text": "",
        },
        "hero": {
            "badge": "НОВОСТИ",
            "headline": "НЕФТЕСЕРВИСНЫЙ ДАЙДЖЕСТ",
            "subtitle": "Технологии, рынок и возможности для бизнеса",
            "image_url": "",
        },
        "issue": {
            "title_template": "Нефтесервисный дайджест",
            "title_template_with_month": "Нефтесервисный дайджест · {month}",
            "period_label_all": "за всё время",
            "preheader": "Ключевые новости и обзоры нефтесервисного рынка",
            "intro_template": (
                "Уважаемые коллеги! Представляем ключевые новости и обзоры нефтесервисного рынка, "
                "которые помогают отслеживать технологические тренды, рыночную динамику "
                "и возможности для развития бизнеса."
            ),
            "intro_template_with_month": (
                "Уважаемые коллеги! Представляем ключевые новости и обзоры за {month}, "
                "которые помогают отслеживать технологические тренды, рыночную динамику "
                "и возможности для развития нефтесервисного бизнеса."
            ),
            "highlights_title": "Главное за период",
            "news_title": "Новости",
            "read_more_label": "ЧИТАТЬ ДАЛЕЕ",
            "empty_summary_text": "Суть ещё не сформирована.",
            "preview_empty_text": "В текущей выборке нет сигналов для превью.",
        },
        "footer": {
            "contact_text": "",
            "contact_email": "",
            "note": "Информационная рассылка",
            "socials": [],
        },
        # Обложка PDF в формате эксперта (#161). Значения только на сервере: в репозитории пусто, пустое поле: нет
        # элемента в выпуске. Файлы баннера, логотипа и QR лежат рядом с файлом брендинга, здесь их имена.
        "cover": {
            "banner_file": "",
            "logo_file": "",
            "masthead_caption": "",
            "tab_text": "",
            "intro": "",
            "platform_title": "",
            "platform_url": "",
            "telegram_url": "",
            "qr_file": "",
            "feedback_email": "",
            "platform_note": "",
        },
        # Шрифт DOCX: имя шрифта бренда, установленного у читателя. Значения только на сервере, в репозитории пусто:
        # пустое имя, и Word берёт Arial. Письмо и PDF рисуются шрифтом бренда с сервера (brand_fonts).
        "fonts": {
            "office_family": "",
            "office_condensed_family": "",
        },
        "highlights": {
            "analytics_source_keywords": [
                "mckinsey",
                "wood mac",
                "woodmac",
                "wood mackenzie",
                "rystad",
                "deloitte",
                "iea",
                "eia",
                "bcg",
                "petroleum economist",
                "hart",
                "rigzone",
                "s&p",
                "ihs",
                "mit",
                "bloomberg",
            ],
            "analytics_category_keywords": ["аналит", "обзор", "прогноз", "рынок", "исследов", "report"],
            "business_category_keywords": [
                "бизнес",
                "m&a",
                "сделк",
                "инвест",
                "контракт",
                "возможност",
                "партнёрств",
                "партнерств",
                "локализац",
                "экспорт",
            ],
            "cards": [
                {
                    "metric": "total",
                    "icon": "doc",
                    "prefix": "",
                    "suffix": "",
                    "noun_one": "новость",
                    "noun_few": "новости",
                    "noun_many": "новостей",
                },
                {
                    "metric": "analytics",
                    "icon": "chart",
                    "prefix": "аналитических",
                    "suffix": "",
                    "noun_one": "материал",
                    "noun_few": "материала",
                    "noun_many": "материалов",
                },
                {
                    "metric": "business",
                    "icon": "people",
                    "prefix": "",
                    "suffix": "для бизнеса",
                    "noun_one": "возможность",
                    "noun_few": "возможности",
                    "noun_many": "возможностей",
                },
            ],
        },
    }
    path = _branding_read_path()
    if path is None:
        return defaults
    loaded = json.loads(path.read_text(encoding="utf-8"))
    return {
        "header": {**defaults["header"], **(loaded.get("header") or {})},
        "hero": {**defaults["hero"], **(loaded.get("hero") or {})},
        "issue": {**defaults["issue"], **(loaded.get("issue") or {})},
        "footer": {**defaults["footer"], **(loaded.get("footer") or {})},
        "cover": {**defaults["cover"], **(loaded.get("cover") or {})},
        "fonts": {**defaults["fonts"], **(loaded.get("fonts") or {})},
        "highlights": {**defaults["highlights"], **(loaded.get("highlights") or {})},
    }


def get_digest_branding() -> dict:
    return _load_digest_branding()


def save_digest_branding(payload: dict) -> dict:
    current = _load_digest_branding()
    payload_footer = payload.get("footer") or {}
    # ВАЖНО: пустой список это осознанное «удалить все соцсети», а не «поле не прислали».
    # Раньше стояло `payload_socials or current_socials`, и falsy-пустой список проваливался
    # на старое значение: пользователь удалял ссылки, а после пересборки они возвращались.
    # Различаем именно наличие ключа, а не его истинность.
    if "socials" in payload_footer and payload_footer.get("socials") is not None:
        socials = list(payload_footer["socials"])
    else:
        socials = list(current["footer"].get("socials") or [])
    merged = {
        "header": {**current["header"], **(payload.get("header") or {})},
        "hero": {**current["hero"], **(payload.get("hero") or {})},
        "issue": {**current["issue"], **(payload.get("issue") or {})},
        "footer": {
            **current["footer"],
            **payload_footer,
            "socials": socials,
        },
        # Обложку PDF правят на сервере (файлы рядом с брендингом): экран её не присылает, сохранение её не теряет.
        "cover": current["cover"],
        "fonts": current["fonts"],
        "highlights": {
            **current["highlights"],
            **(payload.get("highlights") or {}),
        },
    }
    path = _branding_store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return merged


def build_digest_content(
    month: str | None = None,
    limit: int = 20,
    min_score: float = 60,
    max_score: float | None = None,
    search: str | None = None,
    top_tag: str | None = None,
) -> dict:
    branding = _load_digest_branding()
    issue_cfg = branding["issue"]
    rows = []
    # Выпуск один на всех (#111): отметки и черновик месяца общие, кто бы ни собирал выпуск:
    # экран, выгрузка или команда на сервере. Состав без фильтров: repository.issue_composition.
    if month:
        saved_digest = repository.get_monthly_digest(month)
        saved_ids = [int(item["article_id"]) for item in (saved_digest or {}).get("items", []) if item.get("article_id") is not None]
        if saved_ids:
            # Черновик задаёт порядок, но в выпуск идёт только то, что человек держит «в
            # дайджест» сейчас: снятая после сохранения статья уходит и из выгрузки. И только
            # статьи месяца выпуска: черновик до 29.09 («Все месяцы») хранит и чужие (ревью #84).
            # Лимит, после отбора: чужая статья не занимает место своей.
            rows = repository.digest_items_by_article_ids(saved_ids, month=month)[:limit]
            # В черновике хранятся только статьи (monthly_digest_items.article_id → articles).
            # Сигналы радара, выбранные в дайджест, добавляются заново: иначе после
            # «Сохранить черновик» они из выпуска пропадали. Если все статьи черновика с тех
            # пор скрыты, остаётся прежний откат к текущей подборке (ниже): она сигналы включает.
            if rows:
                rows = [
                    *rows,
                    *[
                        row
                        for row in repository.digest_candidates(
                            month=month, limit=limit, min_score=min_score,
                            max_score=max_score, search=search, top_tag=top_tag,
                        )
                        if row.get("item_type") == "signal"
                    ],
                ]
    if not rows:
        rows = repository.digest_candidates(
            month=month,
            limit=limit,
            min_score=min_score,
            max_score=max_score,
            search=search,
            top_tag=top_tag,
        )
        # Сигналы радара в черновике не хранятся и с черновиком идут после его статей. Без черновика: так же
        # (решение владельца 24.10: один список на экране в порядке PDF): статьи по баллу, за ними сигналы по баллу.
        rows = [
            *(row for row in rows if row.get("item_type") != "signal"),
            *(row for row in rows if row.get("item_type") == "signal"),
        ]
    news = []
    # Позиции выпуска для PDF в формате эксперта (#161): тот же состав, что у письма, но суть целиком, а поля материала
    # (раздел, рубрика, подпись, критерии, связь) с его сигнала: digest_materials.
    positions = []
    for row in rows:
        # Рубрика письма и DOCX, заглушка картинки и сводные цифры идут по теме публикации
        # (repository.publication_joins): у статьи с сигналом ленты тема сигнала, одна из 13 корневых тематик (родителя
        # у неё нет), у статьи без сигнала «родитель / тег», как раньше; у карточки радара её тема.
        tag = row.get("tag_name") or "Без тега"
        if row.get("parent_tag_name"):
            tag = f"{row['parent_tag_name']} / {tag}"
        # День в карточке. У карточки радара его считает сборщик (published_on: поступление на
        # радар: по Москве), у статьи: день даты публикации, как раньше.
        published_on = row.get("published_on") or (row["published_at"].date() if row.get("published_at") else None)
        published = published_on.isoformat() if published_on else None
        glossary_context = _digest_glossary_context(row, tag)
        # Эмодзи, после глоссария и до вёрстки: из этой одной структуры `news`
        # растут все три формата (HTML, DOCX, PDF), поэтому шов здесь единственный.
        # Заголовок берётся ОРИГИНАЛЬНЫЙ (не title_ru), а телеграм-заголовок лепится
        # из первого предложения поста: без чистки «🔥» уезжает прямо в выпуск.
        title = strip_emoji(enforce_glossary_text(row.get("title") or "", glossary_context))
        summary = strip_emoji(enforce_glossary_text(row.get("summary") or "", glossary_context))
        # Сигнал радара, не статья: его номер из таблицы signals. Раньше он уезжал в
        # article_id, и сохранение черновика падало на внешнем ключе или цепляло чужую статью.
        item_type = row.get("item_type") or "article"
        # Общее у позиции письма и PDF: кто она, заголовок, ссылка, балл. Балл статьи берётся у её публикации (балл
        # сигнала ленты, None у сигнала без балла): по нему идут письмо и DOCX без черновика и карточки PDF в рубрике.
        score = float(row["total_score"]) if row.get("total_score") is not None else None
        position = {
            "item_type": item_type,
            "article_id": row["id"] if item_type == "article" else None,
            "signal_id": row["id"] if item_type == "signal" else None,
            "title": title,
            "url": row["url"],
            "score": score,
        }
        news.append(
            {
                "category": tag,
                **position,
                "source": row["source_name"],
                "published_at": published,
                "tag": tag,
                # Подпись балла статьи по правилу витрин (signal_scoring.label), как в /api/articles; у карточки радара
                # прежняя.
                "score_label": (row.get("score_label") if item_type == "signal"
                                else signal_scoring.label(score, row.get("score_band"))),
                "summary": _compact_digest_summary(summary, title, lead=digest_materials.prints_lead(month)),
                "image_url": row.get("image_url") or "",
            }
        )
        positions.append(
            {
                **position,
                "summary": _digest_summary_text(summary, title),
                # Своя картинка: та, что платформа уже знает (у статьи ленты); годна ли она, видно при печати.
                "image_url": "" if _is_unusable_digest_image_url(row.get("image_url")) else row["image_url"],
                "root_tag": row.get("parent_tag_name") or row.get("tag_name"),
            }
        )
    _attach_item_kinds(news)
    sections = digest_materials.sections(positions, month=month)
    readiness = material_readiness.attach(sections, month)
    title_template = issue_cfg["title_template_with_month"] if month else issue_cfg["title_template"]
    intro_template = issue_cfg["intro_template_with_month"] if month else issue_cfg["intro_template"]
    month_text = _issue_month_text(month)
    title = title_template.format(month=month_text)
    intro = intro_template.format(month=month_text)
    return {
        "month": month,
        "title": title,
        "issue": {
            "title": title,
            "period": month_text or issue_cfg["period_label_all"],
            "preheader": issue_cfg["preheader"],
            "intro": intro,
            "highlights_title": issue_cfg["highlights_title"],
            "news_title": issue_cfg["news_title"],
            "read_more_label": issue_cfg["read_more_label"],
            "empty_summary_text": issue_cfg["empty_summary_text"],
            "preview_empty_text": issue_cfg["preview_empty_text"],
        },
        "hero": {
            "badge": branding["hero"]["badge"],
            "headline": branding["hero"]["headline"],
            "subtitle": branding["hero"]["subtitle"],
            "image_url": branding["hero"]["image_url"],
        },
        "news": news,
        "items": news,
        # PDF в формате эксперта (#161): разделы с карточками, обложка и название с темой документа.
        "sections": sections,
        # Готовность выпуска месяца (#199): сколько материалов и сколько из них не готовы, без фильтров экрана.
        "readiness": readiness,
        "cover": digest_materials.cover(month, sections),
        "document": digest_materials.document(month, sections, name=issue_cfg["title_template"]),
        "highlights": _digest_highlights(news, branding.get("highlights")),
        "footer": {
            "contact_text": branding["footer"]["contact_text"],
            "contact_email": branding["footer"]["contact_email"],
            "note": branding["footer"]["note"],
            "socials": branding["footer"]["socials"],
        },
        "branding": branding,
    }



# Плашка «Технология / Бизнес» у элемента выпуска (решение владельца 23.10): на экране сборки и в самом выпуске.
ITEM_KIND_LABELS = {"technology": "Технология", "business": "Бизнес"}
# Цвета плашки в выпуске, из палитры выпуска (синий заголовков, оранжевый «Читать далее»); текст к фону 8,1:1 и 6,7:1.
_KIND_BADGE_COLORS = {"technology": ("#003da6", "#e6eefa"), "business": ("#9a2e00", "#fdeee7")}


def _attach_item_kinds(news: list[dict]) -> None:
    by_article, by_signal = repository.digest_item_kinds(
        [item["article_id"] for item in news if item.get("article_id")],
        [item["signal_id"] for item in news if item.get("signal_id")],
    )
    for item in news:
        kind = by_article.get(item["article_id"]) if item.get("article_id") else by_signal.get(item.get("signal_id"))
        item["kind"] = kind if kind in ITEM_KIND_LABELS else None
        item["kind_label"] = ITEM_KIND_LABELS.get(kind or "")


def _render_kind_badge(item: dict) -> str:
    kind = item.get("kind")
    if kind not in _KIND_BADGE_COLORS or not item.get("kind_label"):
        return ""
    color, background = _KIND_BADGE_COLORS[kind]
    return (
        f'<div class="news-card-kind" style="display:inline-block;margin:0 0 6px 0;padding:2px 8px;'
        f'border-radius:10px;background:{background};color:{color};font-size:11px;line-height:16px;'
        f'font-weight:bold;letter-spacing:.06em;text-transform:uppercase;">{_html(item["kind_label"])}</div>'
    )


def _issue_month_text(month: str | None) -> str:
    """Месяц в шапке выпуска словами: «2026-09» → «сентябрь 2026 г».

    Правка заказчика 24.08 (#428915) к выпуску за август: «за 2026-08» → «за август
    2026 г», и в заголовке выпуска. Незнакомая строка месяца остаётся как есть."""
    if not month:
        return ""
    try:
        return f"{feed_window.month_label(feed_window.parse_month(month))} г"
    except ValueError:
        return month


def _render_footer_contact(footer: dict) -> str:
    """Футер письма: контактная строка собирается ТОЛЬКО из непустых частей.

    Раньше адрес и текст подставлялись в шаблон напрямую, и пустой контакт давал
    висящую ссылку `mailto:` и осиротевший разделитель. После снятия корпоративного
    адреса (требование правообладателя, 11.09.2026) пустой контакт: штатный случай,
    поэтому блок рендерится по частям."""
    contact_text = (footer.get("contact_text") or "").strip()
    contact_email = (footer.get("contact_email") or "").strip()
    note = (footer.get("note") or "").strip()

    lines = []
    if contact_text:
        lines.append(
            f'<span style="color:#ffffff;font-weight:bold;">{_html(contact_text)}</span>'
        )
    tail = []
    if contact_email:
        tail.append(f'<a href="mailto:{_html(contact_email)}">{_html(contact_email)}</a>')
    if note:
        tail.append(_html(note))
    if tail:
        lines.append(" &middot; ".join(tail))
    return "<br>".join(lines)


# Имя шрифта из брендинга идёт в атрибут style письма: только буквы, цифры, пробел, точка, дефис и подчёркивание.
_FONT_NAME = re.compile(r"^[\w .-]{1,60}$")


def font_stack(branding: dict, *, condensed: bool = False, sep: str = ",") -> str:
    """Семейства шрифта письма: шрифт бренда (встроенный @font-face из файлов на сервере), затем шрифт бренда,
    установленный у читателя (блок fonts брендинга: почтовые клиенты вырезают @font-face), затем Arial."""
    fonts = (branding or {}).get("fonts") or {}
    names = [brand_fonts.CONDENSED, brand_fonts.SANS] if condensed else [brand_fonts.SANS]
    office = [fonts.get("office_condensed_family"), fonts.get("office_family")] if condensed else [fonts.get("office_family")]
    for name in office:
        name = str(name or "").strip()
        if name and _FONT_NAME.match(name) and name not in names:
            names.append(name)
    return sep.join([f"'{name}'" for name in names] + ["Arial", "Helvetica", "sans-serif"])


def render_digest_email(content: dict) -> str:
    """Письмо выпуска из issue/hero/news/footer: тот же HTML для экрана и выгрузки HTML (DOCX собирается из тех же
    news). PDF в формате эксперта собирается отдельно (digest_pdf, #161)."""
    template = (TEMPLATE_DIR / EMAIL_TEMPLATE).read_text(encoding="utf-8")
    news_items = content.get("news", [])
    branding = content.get("branding") or _load_digest_branding()
    news_sections = _render_news_sections(news_items, content.get("issue") or {})
    values = {
        "header_brand_text": _html(branding.get("header", {}).get("brand_text")),
        "header_brand_suffix": _html(branding.get("header", {}).get("brand_suffix")),
        "header_department_text": _html(branding.get("header", {}).get("department_text")),
        # Шрифт бренда, как у PDF; почтовые клиенты его вырезают, остаётся установленный у читателя или Arial.
        "font_face_style": digest_pdf.font_faces(),
        "font_stack": font_stack(branding),
        "font_stack_condensed": font_stack(branding, condensed=True),
        "font_stack_condensed_spaced": font_stack(branding, condensed=True, sep=", "),
        "issue_title": _html(content.get("issue", {}).get("title")),
        "issue_preheader": _html(content.get("issue", {}).get("preheader")),
        "issue_intro": _html(content.get("issue", {}).get("intro")),
        "highlights_section": "",
        "news_sections": news_sections,
        # Hero: утверждённый баннер: внешний URL из brandinга, иначе встроенная картинка.
        "hero_img_src": _html(content.get("hero", {}).get("image_url")) or _hero_data_uri(),
        "hero_alt": _html(HERO_ALT),
        "footer_contact_block": _render_footer_contact(content.get("footer", {})),
        "footer_socials_html": _render_footer_socials(content.get("footer", {}).get("socials") or branding.get("footer", {}).get("socials") or [],
                                                      font_stack(branding)),
    }
    return template.format(**values)


# The export is the exact same branded document as the email: one source of truth.
def render_digest_export_html(content: dict) -> str:
    return render_digest_email(content)


def _html(value: object) -> str:
    return escape("" if value is None else str(value), quote=True)


def _digest_glossary_context(row: dict, tag: str) -> dict:
    return {
        "title": row.get("title") or "",
        "title_ru": row.get("title_ru") or "",
        "summary": row.get("summary") or "",
        "raw_text": row.get("raw_text") or "",
        "source_category": tag,
        "language": row.get("language") or "",
    }


def _digest_summary_text(summary: str, title: str) -> str:
    """Суть материала для выпуска целиком: пробелы сведены, повтор заголовка в начале снят. Материал PDF несёт её так
    (её правит экран «Дайджест»), лист печатает начало (summary_text.lead); письмо и DOCX режут начало по площади
    карточки (_compact_digest_summary)."""
    text = re.sub(r"\s+", " ", (summary or "").strip())
    # Our summaries often start with the article title prefix. Remove it for the digest.
    title_prefix = f"{(title or '').strip()}:"
    if title and text.lower().startswith(title_prefix.lower()):
        text = text[len(title_prefix):].strip()
    return text


def _compact_digest_summary(summary: str, title: str, max_chars: int = 250, *, lead: bool = True) -> str:
    """Суть для карточки выпуска: целыми предложениями, сколько входит в площадь карточки: около трёх строк
    колонки 600 px (решение владельца 23.10: текст ровно вмещается в отведённое место, без обрыва фразы).
    Первое предложение длиннее места: обрезка по слову с многоточием. lead: режется начало сути (summary_text.lead), как
    в PDF, подробности за ним в выпуск не идут; выпуски до digest_materials.SUMMARY_LEAD_SINCE: прежний разбор на
    предложения по всему тексту, письмо и DOCX закрытого месяца не меняются."""
    if not (summary or "").strip():
        return ""
    text = _digest_summary_text(summary, title)
    if lead:
        return summary_text.prefix(summary_text.lead(text), max_chars)
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text) if part.strip()]
    taken = ""
    for sentence in sentences:
        joined = f"{taken} {sentence}".strip()
        if len(joined) > max_chars:
            break
        taken = joined
    if taken:
        return taken
    return summary_text.clipped(sentences[0] if sentences else text, max_chars)


_HL_ICONS = {
    "doc": '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#ffffff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4"/><line x1="10" y1="13" x2="15" y2="13"/><line x1="10" y1="17" x2="15" y2="17"/></svg>',
    "chart": '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#ffffff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 16 9 11 13 14 20 6"/><polyline points="15 6 20 6 20 11"/></svg>',
    "people": '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#ffffff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="9" r="3"/><path d="M3.5 20a5.5 5.5 0 0 1 11 0"/><path d="M16 7.5a3 3 0 0 1 0 5.5"/><path d="M15.5 14.5a5.5 5.5 0 0 1 5 5.5"/></svg>',
}


def _digest_highlights(news: list[dict], config: dict | None = None) -> list[dict]:
    """KPI выпуска для блока «Главное за период»: всего новостей, аналитических
    материалов, бизнес-возможностей. Аналитику/возможности оцениваем эвристикой
    по источнику/категории (правила можно уточнить позже)."""
    defaults = _load_digest_branding().get("highlights") or {}
    config = {**defaults, **(config or {})}

    def cat(n: dict) -> str:
        return (n.get("category") or "").lower()

    def src(n: dict) -> str:
        return (n.get("source") or "").lower()

    analytic_src = tuple(str(item).lower() for item in config.get("analytics_source_keywords") or [])
    analytic_kw = tuple(str(item).lower() for item in config.get("analytics_category_keywords") or [])
    business_kw = tuple(str(item).lower() for item in config.get("business_category_keywords") or [])
    analytics = sum(
        1
        for n in news
        if any(k in cat(n) for k in analytic_kw) or any(s in src(n) for s in analytic_src)
    )
    business = sum(1 for n in news if any(k in cat(n) for k in business_kw))
    total = len(news)
    metric_values = {
        "total": total,
        "analytics": analytics,
        "business": business,
    }
    cards = config.get("cards") or []
    if not cards:
        cards = _load_digest_branding()["highlights"]["cards"]
    result = []
    for card in cards:
        metric = str(card.get("metric") or "total")
        value = int(metric_values.get(metric, 0))
        prefix = str(card.get("prefix") or "").strip()
        suffix = str(card.get("suffix") or "").strip()
        noun = digest_materials.plural(
            value,
            str(card.get("noun_one") or "материал"),
            str(card.get("noun_few") or "материала"),
            str(card.get("noun_many") or "материалов"),
        )
        label = " ".join(part for part in [prefix, noun, suffix] if part).strip()
        result.append(
            {
                "metric": metric,
                "value": value,
                "icon": str(card.get("icon") or "doc"),
                "label": label,
            }
        )
    return result


def _render_highlights(highlights: list[dict]) -> str:
    """KPI-плашки: иконка + крупное число + подпись."""
    if not highlights:
        return ""
    width = f"{max(1, int(100 / max(1, len(highlights))))}%"
    cells = []
    for h in highlights:
        icon = _HL_ICONS.get(h.get("icon", ""), "")
        cells.append(
            f'<td width="{width}" valign="top" style="padding:0 10px 0 0;">'
            '<table role="presentation" cellspacing="0" cellpadding="0" border="0"><tr>'
            '<td valign="middle" width="58">'
            '<div style="width:46px;height:46px;background:#003da6;border-radius:8px;text-align:center;line-height:46px;">'
            f'{icon}</div></td>'
            '<td valign="middle" style="padding-left:10px;">'
            f'<div style="font-size:26px;line-height:28px;color:#003da6;font-weight:bold;">{_html(h.get("value"))}</div>'
            f'<div class="highlights-label">{_html(h.get("label"))}</div>'
            '</td></tr></table></td>'
        )
    return (
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">'
        f'<tr>{"".join(cells)}</tr></table>'
    )


def _render_highlights_section(issue: dict, highlights: list[dict]) -> str:
    if not highlights:
        return ""
    title = issue.get("highlights_title") or "Главное за период"
    highlights_html = _render_highlights(highlights)
    return f"""
          <tr>
            <td style="padding:8px 36px 14px 36px;">
              <table class="highlights-card" role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border:1px solid #d9e3f3;border-radius:8px;background:#f7faff;">
                <tr>
                  <td style="padding:18px 18px 16px 18px;">
                    <div style="font-family:'Brand Sans Condensed','Brand Sans',Arial,Helvetica,sans-serif;font-size:30px;line-height:36px;color:#003da6;font-weight:bold;letter-spacing:.10em;text-transform:uppercase;margin-bottom:16px;">{_html(title)}</div>
                    {highlights_html}
                  </td>
                </tr>
              </table>
            </td>
          </tr>"""


def _render_news_sections(news_items: list[dict], issue: dict) -> str:
    title = issue.get("news_title") or "Новости"
    if not news_items:
        return f'<div class="news-section-title">{_html(title)}</div>'
    items_html = "\n".join(
        '<tr><td style="padding:0;">'
        f'{_render_news_item(item, issue)}'
        "</td></tr>"
        for item in news_items
    )
    return (
        '<div class="news-page">'
        '<table class="news-repeat-table" role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">'
        f'<thead><tr><td style="padding:0;"><div class="news-section-title">{_html(title)}</div></td></tr></thead>'
        f'<tbody>{items_html}</tbody>'
        "</table>"
        "</div>"
    )


def _render_news_item(item: dict, issue: dict | None = None) -> str:
    """Карточка новости (формат референса коллеги): фото + заголовок сверху,
    ниже: краткое описание и строка «Читать далее | теги». Карточка не должна
    разрываться между страницами (CSS .news-card { break-inside: avoid })."""
    issue = issue or {}
    image_url = item.get("image_url") or ""
    summary = item.get("summary") or issue.get("empty_summary_text") or "Суть ещё не сформирована."
    read_more_label = issue.get("read_more_label") or "ЧИТАТЬ ДАЛЕЕ"
    # У материала коллеги без ссылки (файл, событие своими словами) читать дальше негде: пустая ссылка вела бы
    # никуда (ревью PR #155), как в DOCX.
    read_more = (
        f'<a href="{_html(item.get("url"))}" style="color:#e83d08;text-decoration:none;font-size:13px;line-height:18px;'
        f'font-weight:bold;letter-spacing:.06em;text-transform:uppercase;">{_html(read_more_label)} &#8594;</a>'
        if item.get("url") else ""
    )
    meta = _render_news_meta(item)
    if image_url and not _is_unusable_digest_image_url(image_url):
        media = (
            f'<img class="news-card-image" src="{_html(image_url)}" width="130" height="86" alt="{_html(item.get("title"))}" '
            'style="display:block;width:130px;height:86px;object-fit:cover;border-radius:6px;border:0;">'
        )
    else:
        # Для статей без изображения рисуем стабильную заглушку по верхнему тегу:
        # карточки одной рубрики всегда получают одинаковый фон/подпись.
        placeholder = _news_placeholder_data_uri(item.get("category"))
        media = (
            f'<img class="news-card-image" src="{placeholder}" width="130" height="86" alt="" '
            'style="display:block;width:130px;height:86px;border-radius:6px;border:0;">'
        )
    return f"""
              <table class="news-card" role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin:0 0 18px 0;border:1px solid #d9e3f3;border-radius:8px;background:#ffffff;">
                <tr>
                  <td width="158" valign="top" style="padding:12px 14px 8px 12px;">
                    {media}
                  </td>
                  <td valign="top" style="padding:14px 16px 8px 0;">
                    {_render_kind_badge(item)}
                    <div class="news-card-title">{_html(item.get("title"))}</div>
                  </td>
                </tr>
                <tr>
                  <td colspan="2" valign="top" style="padding:0 16px 14px 16px;">
                    <div class="news-card-summary">{_html(summary)}</div>
                    {meta}
                    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin-top:8px;">
                      <tr>
                        <td align="left" valign="middle">
                          {read_more}
                        </td>
                        <td align="right" valign="middle">
                          <span class="news-card-tag">{_html(item.get("category"))}</span>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>
              </table>"""


def _render_news_meta(item: dict) -> str:
    parts = []
    source = str(item.get("source") or "").strip()
    if source:
        parts.append(source)
    published = _format_digest_date(item.get("published_at"))
    if published:
        parts.append(published)
    if not parts:
        return ""
    return f'<div class="news-card-meta">{_html(" · ".join(parts))}</div>'


def _render_footer_socials(socials: list[dict], fonts: str = "'Brand Sans',Arial,Helvetica,sans-serif") -> str:
    if not socials:
        return ""
    cells = []
    for item in socials:
        icon = _footer_social_icon_svg(item)
        cells.append(
            '<td style="padding:0 7px;">'
            '<div style="width:36px;height:36px;background:#ffffff;border-radius:50%;'
            'text-align:center;line-height:36px;display:inline-block;'
            f'color:{_html(item.get("accent") or "#262d3c")};'
            f"font-weight:bold;font-size:13px;font-family:{fonts};"
            f'" title="{_html(item.get("label"))}">{icon}</div>'
            "</td>"
        )
    return "".join(cells)


def _footer_social_icon_svg(item: dict) -> str:
    label = str(item.get("label") or "").strip().lower()
    text = str(item.get("text") or "").strip()
    accent = _html(item.get("accent") or "#262d3c")
    key = re.sub(r"[^a-zа-я0-9+]+", "", label, flags=re.IGNORECASE)
    if key in {"vk", "вк"}:
        return (
            '<svg width="36" height="36" viewBox="0 0 36 36" xmlns="http://www.w3.org/2000/svg" '
            'style="display:block;">'
            f'<path fill="{accent}" d="M9.8 12.3h3.1c.1 3.1 1.4 5 2.5 5.4v-5.4h2.9v3.1c1.1-.1 2.2-1.7 2.6-3.1h3.1c-.5 1.9-1.8 3.4-3 4.1 1.3.6 2.7 2 3.3 4.4h-3.4c-.4-1.4-1.4-2.5-2.6-2.7v2.7h-.4c-5.2 0-7.9-3.4-8.1-8.5z"/>'
            "</svg>"
        )
    if key in {"telegram", "tg", "телеграм"}:
        return (
            '<svg width="36" height="36" viewBox="0 0 36 36" xmlns="http://www.w3.org/2000/svg" '
            'style="display:block;">'
            f'<path fill="{accent}" d="M25.9 10.7 8.7 17.3c-1.2.5-1.2 1.1-.2 1.4l4.4 1.4 1.7 5.2c.2.6.3.8.7.8.4 0 .6-.2.9-.5l2.1-2 4.4 3.2c.8.4 1.3.2 1.5-.7l2.8-13.3c.3-1.1-.4-1.6-1.1-1.3zm-3.8 3.1-7.9 7.1-.3 3.1-1.2-4.1 9.4-6.1z"/>'
            "</svg>"
        )
    if key in {"youtube", "ютуб"}:
        return (
            '<svg width="36" height="36" viewBox="0 0 36 36" xmlns="http://www.w3.org/2000/svg" '
            'style="display:block;">'
            f'<path fill="{accent}" d="M26.1 13.5c-.2-.9-.9-1.6-1.8-1.8C22.8 11.3 18 11.3 18 11.3s-4.8 0-6.3.4c-.9.2-1.6.9-1.8 1.8-.4 1.6-.4 4.9-.4 4.9s0 3.3.4 4.9c.2.9.9 1.6 1.8 1.8 1.5.4 6.3.4 6.3.4s4.8 0 6.3-.4c.9-.2 1.6-.9 1.8-1.8.4-1.6.4-4.9.4-4.9s0-3.3-.4-4.9z"/>'
            '<path fill="#fff" d="m16.4 21.3 5-2.9-5-2.9v5.8z"/>'
            "</svg>"
        )
    if key in {"rt", "rutube", "рутуб"}:
        return (
            '<svg width="36" height="36" viewBox="0 0 36 36" xmlns="http://www.w3.org/2000/svg" '
            'style="display:block;">'
            f'<rect x="8" y="12" width="20" height="12" rx="3" fill="{accent}"/>'
            '<path fill="#fff" d="M15.2 20.8v-5.4h4.2c1.5 0 2.4.8 2.4 2 0 1-.6 1.6-1.4 1.9l1.5 1.5h-2.3l-1.2-1.3h-1.4v1.3h-1.8zm1.8-2.8h2.2c.5 0 .8-.2.8-.6s-.3-.6-.8-.6H17v1.2z"/>'
            "</svg>"
        )
    if key in {"дзен", "dzen", "zen"}:
        return (
            '<svg width="36" height="36" viewBox="0 0 36 36" xmlns="http://www.w3.org/2000/svg" '
            'style="display:block;">'
            f'<circle cx="18" cy="18" r="9" fill="{accent}"/>'
            '<path fill="#fff" d="M17 9.5h2c0 4.1 2.4 6.5 6.5 6.5v2c-4.1 0-6.5 2.4-6.5 6.5h-2c0-4.1-2.4-6.5-6.5-6.5v-2c4.1 0 6.5-2.4 6.5-6.5z"/>'
            "</svg>"
        )
    fallback = _html(text or item.get("label") or "")
    return (
        '<svg width="36" height="36" viewBox="0 0 36 36" xmlns="http://www.w3.org/2000/svg" '
        'style="display:block;">'
        f'<text x="18" y="21.5" text-anchor="middle" font-family="Arial,Helvetica,sans-serif" '
        f'font-size="11" font-weight="700" fill="{accent}">{fallback}</text>'
        "</svg>"
    )


# Палитра заглушек. РАНЬШЕ подбор шёл по словарю с ключами вида "технологии"/"рынок",
# но реальные названия тегов нормализуются в "роботизацияиавтономныесистемы" и т.п.:
# совпадений не было НИ ОДНОГО, поэтому каждая заглушка получала цвет по умолчанию, и
# выпуск выглядел как несколько одинаковых тёмно-синих плиток (жалоба заказчика 03.08).
# Теперь цвет берётся детерминированно по хэшу рубрики: разные рубрики: разные плитки,
# одна и та же рубрика всегда одинаковая, а набор пар остаётся согласованным с брендом.
_PLACEHOLDER_PALETTE: tuple[tuple[str, str], ...] = (
    ("#00317F", "#0B6FD0"),   # корпоративный синий
    ("#0A5C36", "#13A163"),   # зелёный
    ("#8A3208", "#E83D08"),   # оранжевый акцент бренда
    ("#332C7A", "#6C63E0"),   # индиго
    ("#00505C", "#00A0B4"),   # бирюзовый
    ("#5B2350", "#A3448F"),   # пурпурный
    ("#1F3B4D", "#4886B0"),   # стально-синий
    ("#6B4E00", "#C79A0A"),   # охра
)


def _placeholder_palette_for(key: str) -> tuple[str, str]:
    if not key:
        return _PLACEHOLDER_PALETTE[0]
    digest_hex = hashlib.md5(key.encode("utf-8")).hexdigest()[:8]
    return _PLACEHOLDER_PALETTE[int(digest_hex, 16) % len(_PLACEHOLDER_PALETTE)]


def _news_placeholder_data_uri(category: object) -> str:
    raw = str(category or "Новости").strip()
    top = raw.split(" / ", 1)[0].strip() or "Новости"
    key = re.sub(r"[^a-zа-я0-9]+", "", top.lower(), flags=re.IGNORECASE)
    start, end = _placeholder_palette_for(key)
    lines = _placeholder_badge_lines(top)
    # Подпись прижата к низу под затемняющей подложкой, приём из редакционной вёрстки:
    # плитка читается как оформленная обложка рубрики, а не как пустой прямоугольник.
    base_y = 76 if len(lines) == 1 else 66
    label = "".join(
        f"<text x='11' y='{base_y + idx * 11}' font-family='Arial,Helvetica,sans-serif' "
        f"font-size='9.5' font-weight='700' letter-spacing='0.2' fill='#ffffff'>"
        f"{escape(line, quote=True)}</text>"
        for idx, line in enumerate(lines)
    )
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' width='130' height='86' viewBox='0 0 130 86'>"
        "<defs>"
        f"<linearGradient id='g' x1='0' y1='0' x2='1' y2='1'>"
        f"<stop offset='0' stop-color='{start}'/><stop offset='1' stop-color='{end}'/></linearGradient>"
        "<linearGradient id='s' x1='0' y1='0' x2='0' y2='1'>"
        "<stop offset='0' stop-color='#000000' stop-opacity='0'/>"
        "<stop offset='1' stop-color='#000000' stop-opacity='0.55'/></linearGradient>"
        "<clipPath id='c'><rect width='130' height='86' rx='6'/></clipPath>"
        "</defs>"
        "<g clip-path='url(#c)'>"
        "<rect width='130' height='86' fill='url(#g)'/>"
        # Концентрические дуги в правом верхнем углу: ненавязчивый фирменный мотив,
        # чтобы плитка не читалась как «картинка не загрузилась».
        "<g fill='none' stroke='#ffffff' stroke-opacity='0.16' stroke-width='1.4'>"
        "<circle cx='112' cy='16' r='34'/><circle cx='112' cy='16' r='23'/>"
        "<circle cx='112' cy='16' r='12'/></g>"
        "<rect y='34' width='130' height='52' fill='url(#s)'/>"
        f"{label}"
        "</g>"
        "</svg>"
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def _placeholder_badge_lines(label: str, *, max_chars: int = 17, max_lines: int = 2) -> list[str]:
    """Короткая читаемая подпись рубрики: целые слова, максимум две строки.

    Односимвольные обрывки отбрасываются: на длинных тегах вида
    «Рынок, экономика, бизнес-модели, контракты и M&A» прежняя версия выдавала
    строку «КОНТРАКТЫ M A», которая не значит ничего.
    """
    words = re.findall(r"[A-Za-zА-Яа-яЁё0-9]+", str(label).upper())
    words = [word for word in words if len(word) > 1 and word not in {"И", "AND", "ДЛЯ"}]
    if not words:
        return ["НОВОСТИ"]
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and len(candidate) > max_chars:
            lines.append(current)
            current = word
            if len(lines) == max_lines:
                break
        else:
            current = candidate
    if current and len(lines) < max_lines:
        lines.append(current)
    lines = lines[:max_lines] or ["НОВОСТИ"]
    # Если рубрика не поместилась целиком: показываем это многоточием, а не обрывом.
    consumed = sum(len(line.split()) for line in lines)
    if consumed < len(words):
        lines[-1] = lines[-1] + "…"
    return lines


def _is_unusable_digest_image_url(url: object) -> bool:
    """Явно тестовые/локальные/пустые адреса не рендерим как реальные картинки."""
    if not isinstance(url, str) or not url.strip():
        return True
    raw = url.strip()
    try:
        parsed = urlparse(raw)
    except ValueError:  # битый адрес картинки: без картинки, выпуск собирается
        return True
    if parsed.scheme not in {"http", "https", "data"}:
        return True
    if parsed.scheme == "data":
        return False
    host = (parsed.hostname or "").lower()
    if host in {"example.com", "www.example.com", "localhost", "127.0.0.1"}:
        return True
    return False


def _format_digest_date(value: object) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return ""
        try:
            if len(raw) >= 10:
                dt = datetime.fromisoformat(raw[:10])
                return dt.strftime("%d.%m.%Y")
        except ValueError:
            return raw
        return raw
    if hasattr(value, "strftime"):
        try:
            return value.strftime("%d.%m.%Y")
        except Exception:
            return str(value)
    return str(value)


def write_digest_content(path: str | Path, month: str, limit: int = 20,
                         min_score: float = 60, html_path: str | Path | None = None,
                         max_score: float | None = None,
                         search: str | None = None, top_tag: str | None = None) -> dict:
    content = build_digest_content(
        month=month,
        limit=limit,
        min_score=min_score,
        max_score=max_score,
        search=search,
        top_tag=top_tag,
    )
    output_path = Path(path)
    output_path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    result = {"path": str(output_path), "items": len(content["items"])}
    if html_path:
        html_output_path = Path(html_path)
        html_output_path.write_text(render_digest_email(content), encoding="utf-8")
        result["html_path"] = str(html_output_path)
    return result


def save_digest_draft(
    month: str,
    limit: int = 20,
    min_score: float = 60,
    max_score: float | None = None,
    search: str | None = None,
    top_tag: str | None = None,
) -> dict:
    """Build digest content from current selected articles and persist it as a draft."""
    content = build_digest_content(
        month=month,
        limit=limit,
        min_score=min_score,
        max_score=max_score,
        search=search,
        top_tag=top_tag,
    )
    items = [
        {
            "article_id": item["article_id"],
            "section": item.get("category"),
            "editor_note": item.get("summary"),
        }
        for item in content.get("items", [])
        if item.get("article_id") is not None
    ]
    saved = repository.save_monthly_digest(
        month=month,
        title=content.get("title") or f"Нефтесервисный дайджест · {month}",
        items=items,
        status="draft",
    )
    return {**saved, "content_items": len(content.get("items", []))}


def render_digest_pdf(content: dict) -> bytes:
    """PDF выпуска в формате эксперта (#161) через headless Chromium: обложка и листы карточек (digest_pdf). Файлы
    брендинга (баннер, логотип, QR): в каталоге брендинга на сервере."""
    return digest_pdf.render(content, files_dir=_branding_store_path().parent)


# Предпросмотр PDF на экране дайджеста собирает Chromium в процессе API (выгрузка файлом идёт полосой playwright).
# Чтобы экран не держал несколько Chromium сразу и не собирал один и тот же выпуск заново (возврат на вкладку,
# повторное открытие архивного выпуска), сборки идут по одной, а готовый PDF помнится по содержанию выпуска.
_PREVIEW_PDF_LOCK = threading.Lock()
_PREVIEW_PDF_CACHE: OrderedDict[str, bytes] = OrderedDict()
_PREVIEW_PDF_CACHE_SIZE = 4
# Сколько запрос ждёт чужую сборку (обычная идёт 5-20 секунд). У печати Chromium предела нет: зависшая сборка держит
# замок до перезапуска, и запрос без предела навсегда занимал бы поток API, а их 40 на все ручки (ревью PR #155).
_PREVIEW_PDF_WAIT_SECONDS = 60


def render_digest_preview_pdf(content: dict, *, fresh: bool = False) -> bytes:
    """PDF предпросмотра: тот же render_digest_pdf, но по одной сборке за раз и с памятью на последние выпуски.

    Ключ, содержание выпуска целиком (состав, тексты, оформление): сменился черновик, отметка или фильтр: другой
    ключ и новая сборка; тот же выпуск: готовые байты без Chromium. Картинок карточек и файлов брендинга в ключе нет:
    картинки Chromium грузит при сборке, сайт, который не ответил, потом оживает, а файл баннера, логотипа или QR на
    сервере могут заменить под тем же именем. Поэтому «Обновить PDF» (`fresh`) собирает заново мимо памяти, и новый файл
    заменяет прежний (LOW-2 ревью PR #155): предпросмотр снова совпадает с выгрузкой."""
    key = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()
    if not _PREVIEW_PDF_LOCK.acquire(timeout=_PREVIEW_PDF_WAIT_SECONDS):
        raise RuntimeError("PDF сейчас собирается. Повторите через минуту.")
    try:
        cached = None if fresh else _PREVIEW_PDF_CACHE.get(key)
        if cached is not None:
            _PREVIEW_PDF_CACHE.move_to_end(key)
            return cached
        pdf_bytes = render_digest_pdf(content)
        _PREVIEW_PDF_CACHE[key] = pdf_bytes
        _PREVIEW_PDF_CACHE.move_to_end(key)
        while len(_PREVIEW_PDF_CACHE) > _PREVIEW_PDF_CACHE_SIZE:
            _PREVIEW_PDF_CACHE.popitem(last=False)
        return pdf_bytes
    finally:
        _PREVIEW_PDF_LOCK.release()


def _fetch_docx_image(url: str | None, timeout: float = 8) -> bytes | None:
    """Скачать картинку статьи для вставки в Word. Любая ошибка/неподходящий тип → None (пропуск)."""
    if not url or not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return None
    try:
        from oiltech_digest.ingestion import public_net

        # Адрес картинки пришёл со страницы статьи: только публичные адреса.
        with public_net.session() as client:
            resp = client.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0 OilTechDigest"})
        content_type = resp.headers.get("content-type", "")
        if resp.ok and content_type.startswith("image/") and "svg" not in content_type:
            data = resp.content
            if 0 < len(data) <= 8_000_000:  # не тащим гигантские файлы в документ
                return data
    except Exception:
        return None
    return None


#: Сколько DOCX тратит на картинки статей в сумме. Их тянет сам сервер, по одной, с таймаутом
#: 8 с на запрос: молчащий хост стоил 8 с на картинку (замер 29.09: две из сорока: 16,2 с),
#: а экран ждёт документ не дольше 160 с. Бюджет вышел: остальные карточки без картинки.
_DOCX_IMAGES_BUDGET_SECONDS = 30.0


def _docx_hero_bytes(hero: dict | None = None) -> bytes | None:
    hero = hero or {}
    image_url = hero.get("image_url")
    data = _fetch_docx_image(image_url) if image_url else None
    if data:
        return data
    asset = _asset_bytes(HERO_ASSET)
    return asset if asset else None


def _add_docx_hyperlink(paragraph, url: str, text: str, color_hex: str | None = None) -> None:
    """Вставить кликабельную ссылку в параграф python-docx (нативной поддержки нет)."""
    from docx.oxml.ns import qn
    from docx.oxml.shared import OxmlElement

    r_id = paragraph.part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    if color_hex:
        color = OxmlElement("w:color")
        color.set(qn("w:val"), color_hex)
        rpr.append(color)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    rpr.append(underline)
    run.append(rpr)
    text_el = OxmlElement("w:t")
    text_el.text = text
    run.append(text_el)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def _chunk_news_items(news_items: list[dict], size: int = 3) -> list[list[dict]]:
    """Разбить новости на «страницы» по size карточек: для постраничного DOCX
    (render_digest_docx делит новости по 3 с разрывом страницы между чанками).
    HTML-путь больше не использует этот хелпер, но DOCX-путь зависит от него:
    не удалять без правки render_digest_docx."""
    if size <= 0:
        size = 3
    return [news_items[index:index + size] for index in range(0, len(news_items), size)]


def render_digest_docx(content: dict) -> bytes:
    """Render the branded digest to a rich .docx via python-docx.

    Включает шапку бренда, hero, новости с фото, кликабельные ссылки
    «Читать далее» и футер.
    """
    from io import BytesIO

    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor

    issue = content.get("issue") or {}
    hero = content.get("hero") or {}
    news_items = content.get("news") or content.get("items") or []
    footer = content.get("footer") or {}
    header = (content.get("branding") or {}).get("header") or {}
    fonts = (content.get("branding") or {}).get("fonts") or {}
    office_family = fonts.get("office_family") or "Arial"
    office_condensed = fonts.get("office_condensed_family") or office_family

    BRAND_HEX = "003DA6"
    ACCENT_HEX = "E83D08"
    BRAND = RGBColor(0x00, 0x3D, 0xA6)
    ACCENT = RGBColor(0xE8, 0x3D, 0x08)
    GREY = RGBColor(0x66, 0x66, 0x66)

    doc = Document()
    # Шрифт бренда во всём документе (рендерится у получателей, у которых он установлен; иначе Word подставит
    # замену). Имя из брендинга на сервере. Базовый стиль Normal наследуют все абзацы.
    doc.styles["Normal"].font.name = office_family
    if "Title" in doc.styles:
        doc.styles["Title"].font.name = office_condensed
        doc.styles["Title"].font.bold = True
    if "Heading 1" in doc.styles:
        doc.styles["Heading 1"].font.name = office_condensed
        doc.styles["Heading 1"].font.bold = True
    if "Heading 2" in doc.styles:
        doc.styles["Heading 2"].font.name = office_condensed
        doc.styles["Heading 2"].font.bold = True
    section = doc.sections[0]
    section.top_margin = section.bottom_margin = Inches(0.6)
    section.left_margin = section.right_margin = Inches(0.7)

    # --- Шапка бренда ---
    if header.get("brand_text"):
        p = doc.add_paragraph()
        run = p.add_run(header.get("brand_text", ""))
        run.bold = True
        run.font.size = Pt(15)
        run.font.color.rgb = BRAND
        if header.get("brand_suffix"):
            suffix = p.add_run("   " + header["brand_suffix"])
            suffix.font.size = Pt(9)
            suffix.font.color.rgb = GREY
    if header.get("department_text"):
        p = doc.add_paragraph()
        run = p.add_run(header["department_text"])
        run.font.size = Pt(9)
        run.font.color.rgb = GREY

    # --- Hero ---
    if hero.get("badge"):
        p = doc.add_paragraph()
        run = p.add_run(hero["badge"])
        run.bold = True
        run.font.size = Pt(9)
        run.font.color.rgb = ACCENT
    hero_bytes = _docx_hero_bytes(hero)
    if hero_bytes:
        try:
            doc.add_picture(BytesIO(hero_bytes), width=Inches(6.0))
        except Exception:
            pass
    doc.add_heading(hero.get("headline") or issue.get("title") or "Нефтесервисный дайджест", level=0)
    if hero.get("subtitle"):
        p = doc.add_paragraph()
        run = p.add_run(hero["subtitle"])
        run.italic = True
        run.font.size = Pt(11)
    if issue.get("intro"):
        doc.add_paragraph(issue["intro"])

    # --- Новости ---
    read_more = issue.get("read_more_label") or "Читать далее"
    news_chunks = _chunk_news_items(news_items, size=3)
    images_deadline = time.monotonic() + _DOCX_IMAGES_BUDGET_SECONDS
    for chunk_index, chunk in enumerate(news_chunks):
        if chunk_index:
            doc.add_page_break()
        doc.add_heading(issue.get("news_title") or "Новости", level=1)
        for index, item in enumerate(chunk, start=1 + chunk_index * 3):
            if item.get("kind_label"):
                p = doc.add_paragraph()
                run = p.add_run(str(item["kind_label"]).upper())
                run.bold = True
                run.font.size = Pt(8)
                run.font.color.rgb = BRAND if item.get("kind") == "technology" else ACCENT
            doc.add_heading(item.get("title") or f"Материал {index}", level=2)
            remaining = images_deadline - time.monotonic()
            image = _fetch_docx_image(item.get("image_url"), timeout=min(8.0, remaining)) if remaining > 0 else None
            if image:
                try:
                    doc.add_picture(BytesIO(image), width=Inches(2.8))
                except Exception:
                    pass
            meta_parts = []
            if item.get("category"):
                meta_parts.append(str(item["category"]))
            if item.get("source"):
                meta_parts.append(str(item["source"]))
            published = _format_digest_date(item.get("published_at"))
            if published:
                meta_parts.append(published)
            if meta_parts:
                p = doc.add_paragraph()
                run = p.add_run(" · ".join(meta_parts))
                run.font.size = Pt(9)
                run.font.color.rgb = GREY
            if item.get("summary"):
                # По ширине, как в PDF и письме (просьба заказчика 25.08).
                doc.add_paragraph(item["summary"]).alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            if item.get("url"):
                p = doc.add_paragraph()
                _add_docx_hyperlink(p, str(item["url"]), f"{read_more} →", ACCENT_HEX)

    # --- Футер ---
    doc.add_paragraph()
    if footer.get("contact_text") or footer.get("contact_email"):
        p = doc.add_paragraph()
        if footer.get("contact_text"):
            p.add_run(footer["contact_text"] + " ")
        if footer.get("contact_email"):
            _add_docx_hyperlink(p, f"mailto:{footer['contact_email']}", str(footer["contact_email"]), BRAND_HEX)
    socials = footer.get("socials") or []
    labels = " · ".join(s.get("label", "") for s in socials if s.get("label"))
    if labels:
        p = doc.add_paragraph()
        run = p.add_run(labels)
        run.font.size = Pt(9)
        run.font.color.rgb = GREY
    if footer.get("note"):
        p = doc.add_paragraph()
        run = p.add_run(footer["note"])
        run.italic = True
        run.font.size = Pt(8)
        run.font.color.rgb = RGBColor(0x99, 0x99, 0x99)

    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def write_digest_export(
    month: str | None = None,
    export_format: str = "pdf",
    limit: int = 100,
    min_score: float = 0,
    max_score: float | None = None,
    search: str | None = None,
    top_tag: str | None = None,
) -> dict:
    content = build_digest_content(
        month=month,
        limit=limit,
        min_score=min_score,
        max_score=max_score,
        search=search,
        top_tag=top_tag,
    )
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    # Каталог выгрузок общий: без случайного хвоста две выгрузки
    # одного месяца в одну секунду писали один файл, и первый скачивал выпуск второго.
    base_name = f"digest-{month or 'all'}-{stamp}-{secrets.token_hex(3)}"
    normalized_format = "docx" if export_format == "doc" else export_format

    if normalized_format == "pdf":
        path = EXPORTS_DIR / f"{base_name}.pdf"
        path.write_bytes(render_digest_pdf(content))
        media_type = "application/pdf"
    elif normalized_format == "docx":
        path = EXPORTS_DIR / f"{base_name}.docx"
        path.write_bytes(render_digest_docx(content))
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif normalized_format == "json":
        path = EXPORTS_DIR / f"{base_name}.json"
        path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        media_type = "application/json"
    else:  # html
        path = EXPORTS_DIR / f"{base_name}.html"
        path.write_text(render_digest_export_html(content), encoding="utf-8")
        media_type = "text/html; charset=utf-8"

    return {
        "path": str(path),
        "filename": path.name,
        "media_type": media_type,
        "items": len(content["items"]),
        "format": normalized_format,
    }
