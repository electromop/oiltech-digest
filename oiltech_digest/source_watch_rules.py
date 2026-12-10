"""Правила второго шага сторожа вёрстки: чистые функции без сети и базы, их зовут и ядро, и воркер NL.

- Шаблон адреса статей источника выводится из адресов его собранных статей: какие сегменты пути постоянные, где год,
  дата, номер или адрес-слаг. По шаблону опора без селекторов узнаёт статьи источника на странице ленты.
- Каркас страницы: пути из трёх тегов с классами, без текста, без классов-хешей и классов состояния. Новостная лента
  меняется каждый день, а её каркас нет: у живых лент сходство за месяц 0,93-0,98, у редизайна около нуля (замер
  30.11, Rigzone, Интерфакс, Oilfield Technology, World Pipelines).
- Сверка контрольной статьи с эталоном и признаки поломки без эталона: один заголовок, одно начало текста или одна
  дата у разных статей.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
from pathlib import Path
import re
from typing import Any, Iterable
from urllib.parse import parse_qsl, urlsplit

from oiltech_digest.ingestion import dates, normalize

# --- шаблон адреса статей ------------------------------------------------------------------------------------------

_TRACKING = frozenset({"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid",
                       "yclid", "ymclid", "_openstat", "igshid", "mc_cid", "mc_eid"})
_MONTHS = frozenset("january february march april may june july august september october november december "
                    "jan feb mar apr jun jul aug sep sept oct nov dec".split())
# Сегмент-слаг статьи: с дефисом, подчёркиванием, цифрой или расширением файла («news-title-123», «72679.shtml»).
_SLUG_RE = re.compile(r"[-_\d]|\.\w{2,5}$")
# Шаблон без доли истории: группа адресов меньше этой доли (и меньше двух адресов) шаблоном не считается.
_MIN_GROUP_SHARE = 0.1
# Сегмент с не больше чем столькими значениями без цифр, каждое хотя бы дважды: перечень разделов («news|press»).
_MAX_SECTIONS = 3


def _shape(url: str) -> tuple[str, list[str], tuple[str, ...]]:
    try:
        parts = urlsplit((url or "").strip())
        query = parse_qsl(parts.query, keep_blank_values=True)
    except ValueError:
        return "", [], ()
    host = parts.netloc.lower().removeprefix("www.")
    segments = [segment for segment in parts.path.split("/") if segment]
    keys = tuple(sorted({key.lower() for key, _ in query} - _TRACKING))
    return host, segments, keys


def _kind(segment: str) -> str:
    value = segment.lower()
    if re.fullmatch(r"(19|20)\d\d", value):
        return "year"
    if re.fullmatch(r"\d+", value):
        return "number"
    if re.fullmatch(r"(19|20)\d\d[-_.]?\d\d[-_.]?\d\d", value) or value in _MONTHS:
        return "date"
    return "text"


def _part(values: list[str], group_size: int) -> dict[str, Any]:
    kinds = {_kind(value) for value in values}
    counts = Counter(values)
    if "date" in kinds and kinds <= {"date", "year", "number"}:
        return {"kind": "date"}
    sections = not any(ch.isdigit() for value in counts for ch in value)
    if sections and (len(counts) == 1 or (len(counts) <= _MAX_SECTIONS and min(counts.values()) >= 2
                                          and group_size >= 6)):
        return {"kind": "one_of", "values": sorted(counts)}
    if kinds <= {"year"}:
        return {"kind": "year"}
    if kinds <= {"number", "year"}:
        return {"kind": "number"}
    lengths = sorted(len(value) for value in values)
    slugs = sum(1 for value in values if _SLUG_RE.search(value)) / len(values)
    return {"kind": "slug", "strict": slugs >= 0.9, "min_len": lengths[max(0, len(lengths) // 10 - 1)]}


def derive_templates(urls: Iterable[str], limit: int = 3) -> list[dict[str, Any]]:
    """Шаблоны адресов статей по их адресам: группы с одним сайтом, глубиной пути и ключами query, крупные первыми."""
    urls = [url for url in urls if url]
    groups: dict[tuple[str, int, tuple[str, ...]], list[list[str]]] = defaultdict(list)
    for url in urls:
        host, segments, keys = _shape(url)
        if host:
            groups[(host, len(segments), keys)].append(segments)
    templates = []
    for (host, depth, keys), items in sorted(groups.items(), key=lambda item: -len(item[1])):
        if len(items) < 2 or len(items) < _MIN_GROUP_SHARE * len(urls):
            continue
        parts = [_part([segments[i] for segments in items], len(items)) for i in range(depth)]
        templates.append({"host": host, "depth": depth, "query": list(keys), "parts": parts, "seen": len(items)})
    return templates[:limit]


def _part_matches(part: dict[str, Any], segment: str) -> bool:
    kind = part["kind"]
    if kind == "one_of":
        return segment in part["values"]
    if kind == "year":
        return _kind(segment) == "year"
    if kind == "number":
        return _kind(segment) in ("number", "year")
    if kind == "date":
        return _kind(segment) in ("date", "year", "number")
    if part.get("strict") and not _SLUG_RE.search(segment):
        return False
    return len(segment) >= max(3, int(part.get("min_len") or 0) // 2)


def matches(templates: list[dict[str, Any]], url: str) -> bool:
    """Похож ли адрес на статью источника по одному из его шаблонов."""
    host, segments, keys = _shape(url)
    for template in templates:
        if (host, len(segments), list(keys)) != (template["host"], template["depth"], list(template["query"])):
            continue
        if all(_part_matches(part, segment) for part, segment in zip(template["parts"], segments)):
            return True
    return False


def coverage(templates: list[dict[str, Any]], urls: list[str]) -> float:
    """Доля адресов, которые шаблоны узнают: опора годится, только когда история источника им покрыта."""
    urls = [url for url in urls if url]
    return sum(1 for url in urls if matches(templates, url)) / len(urls) if urls else 0.0


def describe_template(template: dict[str, Any]) -> str:
    """Шаблон словами для причины и журнала: «site.com/news/{год}/{слаг}»."""
    names = {"year": "{год}", "number": "{номер}", "date": "{дата}"}
    parts = []
    for part in template["parts"]:
        if part["kind"] == "one_of":
            parts.append("|".join(part["values"]))
        else:
            parts.append(names.get(part["kind"], "{слаг}"))
    query = ("?" + "&".join(template["query"])) if template["query"] else ""
    return template["host"] + "/" + "/".join(parts) + query


# --- каркас страницы -----------------------------------------------------------------------------------------------

_SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "svg", "path", "g", "defs", "symbol", "use",
                        "iframe", "br", "hr", "meta", "link", "source", "picture"})
_STATE_CLASSES = frozenset({"active", "current", "selected", "open", "opened", "closed", "show", "shown", "hide",
                            "hidden", "visible", "invisible", "first", "last", "odd", "even", "expanded", "collapsed",
                            "disabled", "loaded", "lazyloaded", "lazyload", "lazy", "in", "fade"})
# Классы, которые сборщики вёрстки порождают сами (css-1x2y3z, Header__nav__3xYz1, jsx-123): у одного сайта меняются
# от выката к выкату и сходство ломали бы зря.
_GENERATED_CLASS_RE = re.compile(r"\d{3,}|^(css|sc|jsx|svelte|astro|emotion|tw)-|__[a-z0-9_-]{5,}$"
                                 r"|^[a-z]{0,2}\d+[a-z\d]*$")
_PATH_DEPTH = 3
_SKELETON_LIMIT = 4000
# Ниже этого сходства каркас считается другим: живые ленты за месяц 0,93-0,98, LNG Industry за 5 дней 0,89.
LAYOUT_SIMILARITY = 0.5


def _token(element) -> str:
    classes = sorted({name for name in (element.get("class") or "").lower().split()
                      if name not in _STATE_CLASSES and not name.startswith(("is-", "has-", "js-"))
                      and not _GENERATED_CLASS_RE.search(name)})[:4]
    return element.tag.lower() + "".join("." + name for name in classes)


def skeleton(content: bytes | str | None) -> list[str]:
    """Каркас страницы: короткие отпечатки путей из трёх тегов с классами, без текста. Отпечаток, а не путь целиком:
    каркас статей едет ядру в итоге задачи NL и лежит в паспорте источника."""
    if not content:
        return []
    try:
        doc = normalize.parse_html(content)
    except (ValueError, TypeError):
        return []
    body = doc.find(".//body")
    root = body if body is not None else doc
    paths: set[str] = set()
    stack = [(root, ())]
    while stack and len(paths) < _SKELETON_LIMIT:
        element, chain = stack.pop()
        for child in element:
            if not isinstance(child.tag, str) or child.tag.lower() in _SKIP_TAGS:
                continue
            path = (chain + (_token(child),))[-_PATH_DEPTH:]
            paths.add(hashlib.sha1(">".join(path).encode("utf-8")).hexdigest()[:10])
            stack.append((child, path))
    return sorted(paths)


def similarity(first: Iterable[str] | None, second: Iterable[str] | None) -> float | None:
    """Сходство двух каркасов по Жаккару; нечего сравнивать: None."""
    a, b = set(first or ()), set(second or ())
    if not a or not b:
        return None
    return len(a & b) / len(a | b)


def common_frame(skeletons: Iterable[Iterable[str] | None]) -> list[str]:
    """Общая часть каркасов нескольких страниц статей: обвязка сайта без содержимого самих статей."""
    sets = [set(item) for item in skeletons if item]
    return sorted(set.intersection(*sets)) if sets else []


# --- текст, заголовок, дата ----------------------------------------------------------------------------------------

HEAD_CHARS = 300
# Начало текста, одно у разных статей источника: меню, баннер cookie или виджет вместо статьи.
SHARED_HEAD_CHARS = 200
_INVISIBLE_RE = re.compile("[\u00ad\u200b\u200c\u200d\u2060\ufeff]")


def head(text: str | None, chars: int = HEAD_CHARS) -> str:
    """Начало текста для сверки: строчными, без мягких переносов, пробелы схлопнуты."""
    cleaned = _INVISIBLE_RE.sub("", normalize.clean_html(text or "")).lower()
    return re.sub(r"\s+", " ", cleaned).strip()[:chars]


def head_key(text: str | None) -> str:
    """Ключ начала текста для сравнения статей между собой: первые SHARED_HEAD_CHARS знаков уже нормализованного
    начала (head)."""
    return (text or "")[:SHARED_HEAD_CHARS]


def title_key(title: str | None) -> str:
    return re.sub(r"[\W_]+", " ", _INVISIBLE_RE.sub("", title or "").lower()).strip()


def _day(value: Any) -> str | None:
    moment = dates.as_utc(value) if value is not None else None
    return moment.astimezone(timezone.utc).date().isoformat() if moment is not None else None


def _day_text(value: Any) -> str:
    day = _day(value)
    return datetime.fromisoformat(day).strftime("%d.%m.%Y") if day else "без даты"


def _same_head(first: str, second: str) -> bool:
    if first == second:
        return True
    return SequenceMatcher(None, first, second, autojunk=False).ratio() >= 0.9


def quote(text: str | None, chars: int = 70) -> str:
    value = re.sub(r"\s+", " ", text or "").strip()
    return value if len(value) <= chars else value[: chars - 1].rstrip() + "…"


def control_differences(etalon: dict[str, Any], fresh: dict[str, Any]) -> list[str]:
    """Чем свежее извлечение контрольной статьи расходится с эталоном. Заголовок и дату сверяет только тот путь, где
    их даёт страница (у RSS их даёт лента, а старой записи в ленте уже нет)."""
    checks = set(fresh.get("checks") or ("title", "date", "text"))
    differences = []
    if "title" in checks and title_key(etalon.get("title")) != title_key(fresh.get("title")):
        differences.append(f"заголовок «{quote(fresh.get('title'))}» вместо «{quote(etalon.get('title'))}»")
    if "date" in checks and _day(etalon.get("published_at")) != _day(fresh.get("published_at")):
        differences.append(f"дата {_day_text(fresh.get('published_at'))} "
                           f"вместо {_day_text(etalon.get('published_at'))}")
    if not _same_head(etalon.get("head") or "", fresh.get("head") or ""):
        differences.append(f"текст начинается иначе: «{quote(fresh.get('head'))}»")
    before, after = int(etalon.get("chars") or 0), int(fresh.get("chars") or 0)
    if before and after < before / 2:
        differences.append(f"текст короче вдвое: {after} знаков вместо {before}")
    elif before and after > before * 2:
        differences.append(f"текст длиннее вдвое: {after} знаков вместо {before} (хвост или соседние статьи?)")
    return differences


def cross_signs(pairs: list[tuple[dict[str, Any], dict[str, Any]]]) -> list[tuple[str, str]]:
    """Признаки поломки без эталона по свежему извлечению статей одного источника: пары (сохранённое, свежее), где
    сохранённое это статья в базе (у кандидата) или эталон контрольной с датой из базы. Статьи выбраны с разными
    заголовками и разным началом текста, поэтому одинаковое у свежих означает поломку разбора: один заголовок (OPEC
    29.11: «Press Releases» у всех), одно начало текста (виджет Eni 25.09, меню SWPU), одна дата у трёх статей с
    разными датами в базе (Pipeline & Gas Journal: «2025-10-01» у всех). Вид признака: 'title', 'text' или 'date'."""
    signs = []
    titled = [fresh for _, fresh in pairs if "title" in set(fresh.get("checks") or ("title",))]
    titles = Counter(title_key(fresh.get("title")) for fresh in titled if title_key(fresh.get("title")))
    if titles and titles.most_common(1)[0][1] >= 2:
        key, count = titles.most_common(1)[0]
        sample = next(fresh.get("title") for fresh in titled if title_key(fresh.get("title")) == key)
        signs.append(("title", f"один заголовок «{quote(sample)}» у {count} разных статей"))
    heads = Counter(head_key(fresh.get("head")) for _, fresh in pairs if fresh.get("head"))
    if heads and heads.most_common(1)[0][1] >= 2:
        sample, count = heads.most_common(1)[0]
        signs.append(("text", f"одно начало текста «{quote(sample)}» у {count} разных статей"))
    dated = [(stored, fresh) for stored, fresh in pairs if "date" in set(fresh.get("checks") or ("date",))]
    days = Counter(_day(fresh.get("published_at")) for _, fresh in dated if _day(fresh.get("published_at")))
    if days and len({_day(stored.get("stored_published_at")) for stored, _ in dated} - {None}) >= 3:
        day, count = days.most_common(1)[0]
        if count >= 3:
            signs.append(("date", f"одна дата {_day_text(day)} у {count} разных статей"))
    return signs


def shared_head(texts: list[str], *, need: int = 3) -> tuple[int, str] | None:
    """Одно начало текста у `need` и больше статей из последних: сколько и какое. Разные статьи одного источника
    одним началом не совпадают: это меню, баннер cookie или виджет страницы вместо статьи (замер 30.11: у
    Automation.com и Sinopec все 96 статей начинаются с меню сайта)."""
    heads = Counter(head_key(head(text)) for text in texts if len(head_key(head(text))) >= SHARED_HEAD_CHARS)
    if not heads:
        return None
    sample, count = heads.most_common(1)[0]
    return (count, sample) if count >= need else None


# Модули, от которых зависит, какой заголовок, дату и текст извлечёт сбор со страницы статьи. Только они: выкат проб,
# диагностики, предфильтра или реестра источников извлечение не меняет и сверку с эталоном выключать не должен.
EXTRACTION_MODULES = ("article_page.py", "article_fetcher.py", "article_heads.py", "article_tails.py", "dates.py",
                      "article_times.py", "listing_cards.py", "normalize.py", "request_parser.py",
                      "playwright_parser.py", "telegram_parser.py")


@lru_cache(maxsize=1)
def extraction_version() -> str:
    """Отпечаток кода разбора страницы статьи (EXTRACTION_MODULES): после выката, который его меняет, расхождение
    контрольной статьи с эталоном значит новое извлечение, а не поломку сайта."""
    folder = Path(__file__).resolve().parent / "ingestion"
    digest = hashlib.sha256()
    for name in EXTRACTION_MODULES:
        path = folder / name
        digest.update(name.encode("utf-8"))
        digest.update(path.read_bytes() if path.exists() else b"")
    return digest.hexdigest()[:12]
