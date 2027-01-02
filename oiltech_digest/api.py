"""HTTP API for the OilTech Digest admin frontend."""

from __future__ import annotations

import base64
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
import logging
from pathlib import Path
import secrets
import time
from typing import Annotated, Any, Literal

from fastapi import Cookie, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field
from psycopg.rows import dict_row
from psycopg.types.json import Json

from oiltech_digest import admission, auth, auth_limits, background_jobs, brand_fonts, colleague_materials, config, feed_window
from oiltech_digest.benchmarks import run_readiness_benchmark
from oiltech_digest.config import REPO_ROOT
from oiltech_digest.db.connection import get_connection
from oiltech_digest.db import analytics, collection_methods, documents_repo, marks, rejected_sections, repository
from oiltech_digest.logging_utils import setup_logging
from oiltech_digest.maintenance import maintenance_cleanup, maintenance_status
from oiltech_digest import (contract, feedback_agent, feedback_changes, feedback_journal, feedback_weekly,
                            feedback_settings, lanes,
                            rule_check,
                            network_policy, otbor, signal_card, signal_card_filters, signal_scores, signal_scoring,
                            signal_summary)
from oiltech_digest import cabinet_materials, material_readiness, material_signals, summary_text
from oiltech_digest import exchange_api, exchange_reactions, feedback_journal_api, industry_events_api
from oiltech_digest import mac_collector, mac_collector_api, request_guard, security_headers, session_info, stats_api, stats_export
from oiltech_digest import (bot_api, cabinet_api, downloads_api, interest, interest_api, materials_api,
                            notifications_api, profile_api)
from oiltech_digest.db import profile_store, telegram_links_store
from oiltech_digest.api_access import external_worker_refusal, optional_user, require_admin, require_user
from oiltech_digest.processing.pipeline import (
    make_client,
    process_pipeline_articles,
)
from oiltech_digest.readiness import readiness_check
from oiltech_digest.scoring_profiles import ARTICLE_SCORING_PROFILE, SCORING_PROFILES
from oiltech_digest.ingestion import normalize, playwright_parser, request_parser
from oiltech_digest.ingestion import core_page, external_fetch, linkedin_posts, post_images, public_net
from oiltech_digest.db import linkedin_store
from oiltech_digest.documents import external as documents_external
from oiltech_digest.documents import files as document_files
from oiltech_digest.documents import parsing as doc_parsing
from oiltech_digest.documents.model import DocumentError
from oiltech_digest.ingestion.manual_import import ManualImportError, import_article as import_manual_article
from oiltech_digest.ingestion.source_diagnostics import diagnose_source, probe_strategies
from oiltech_digest.processing.digest import (
    build_digest_content,
    get_digest_branding,
    render_digest_email,
    render_digest_preview_pdf,
    save_digest_branding,
    save_digest_draft,
)
from oiltech_digest.processing import digest_materials, external_ai, summary_recalc
from oiltech_digest import company_parents
from oiltech_digest.db import company_description_store, company_parents_repo, issue_edits_store

FRONTEND_DIST_DIR = REPO_ROOT / "frontend" / "dist"

setup_logging("api")
logger = logging.getLogger(__name__)

# Описание API (/docs, /redoc, /openapi.json) не публикуем: оно отвечало без входа и называло все точки сервера.
app = FastAPI(title="OilTech Digest API", docs_url=None, redoc_url=None, openapi_url=None)
# Ворота тела (защита входа 16.11.2026, request_guard.py): предел размера и вход до чтения тела. Добавлены раньше журнала
# запросов: последний добавленный слой внешний, поэтому журнал видит и отказы ворот (413, 401).
app.add_middleware(request_guard.RequestGuard)
# Заголовки безопасности на каждом ответе, и на отказах ворот тела тоже: слой снаружи ворот.
app.add_middleware(security_headers.SecurityHeaders)
app.add_exception_handler(RequestValidationError, request_guard.refused_fields)
# Журнал ОС, недельный срез и настройки контура (#189): маршруты в своём модуле.
app.include_router(feedback_journal_api.router)
# Точка обмена с потребителем выпуска и вкладка «Журнал обмена» (#198): маршруты в своём модуле.
app.include_router(exchange_api.router)
app.include_router(exchange_api.journal_router)
# Кабинет: вход из Telegram по подписи и связка с учёткой, профиль и общества (cabinet_api.py).
app.include_router(cabinet_api.router)
app.include_router(profile_api.router)
app.include_router(materials_api.router)
app.include_router(interest_api.router)
app.include_router(downloads_api.router)
app.include_router(bot_api.router)
app.include_router(stats_api.router)
# Раздел «Конференции»: отраслевые мероприятия (industry_events_api.py).
app.include_router(industry_events_api.router)
# Сбор с Mac: страницы сайтов, которые отказывают сетям хостинга (mac_collector.py).
app.include_router(mac_collector_api.router)
# Колокольчик с уведомлениями (notifications_api.py).
app.include_router(notifications_api.router)
if (FRONTEND_DIST_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST_DIR / "assets"), name="frontend-assets")
# Библиотека мини-приложений Telegram своей закреплённой копией (frontend/public/vendor): не с telegram.org.
if (FRONTEND_DIST_DIR / "vendor").exists():
    app.mount("/vendor", StaticFiles(directory=FRONTEND_DIST_DIR / "vendor"), name="frontend-vendor")


@app.middleware("http")
async def log_requests(request, call_next):
    if request.url.path.startswith(("/assets", "/brand/fonts/")):
        return await call_next(request)

    started = time.perf_counter()
    response = await call_next(request)
    duration_ms = (time.perf_counter() - started) * 1000
    client = request.client.host if request.client else "-"
    logger.info(
        "request method=%s path=%s status=%s duration_ms=%.1f client=%s",
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
        client,
    )
    return response


# Набор допустимых статусов отметки: единый источник правды в repository.ArticleStatus
# (там же кортеж для счётчиков). Колонки статуса: свободный TEXT без CHECK, поэтому
# валидация на границе API, единственное, что не даёт записать мусор: статья с
# неизвестным статусом молча пропадает из всех вкладок (фильтры перечисляют известный набор).
class ArticlePatch(BaseModel):
    status: repository.ArticleStatus | None = None
    selected_for_digest: bool | None = None
    analyst_comment: str | None = None


class SourcePatch(BaseModel):
    enabled: bool | None = None
    url: str | None = None
    rss_url: str | None = None
    parse_strategy: str | None = None
    update_frequency: str | None = None
    listing_url: str | None = None
    listing_strategy: str | None = None
    listing_selector: str | None = None
    article_link_selector: str | None = None
    article_date_selector: str | None = None
    network_region: Literal["auto", "ru", "external", "mac"] | None = None
    network_profile: str | None = None


class SourceCreate(BaseModel):
    name: str
    url: str | None = None
    rss_url: str = ""
    priority: float = 1.0
    category: str | None = None
    update_frequency: str | None = None


class SignalDiscoveryRequest(BaseModel):
    topic: str | None = None
    days: int = 14
    offline: bool = True
    dry_run: bool = False


# Пределы текста отметки, те же в форме (SignalFeedbackForm.LIMITS): вставленная целиком статья раздула бы раздел «Ждут
# решения», который читает администратор. Нулевой символ база не хранит.
FeedbackText = Annotated[str, Field(max_length=5000, pattern=request_guard.STORABLE)]
FeedbackLine = Annotated[str, Field(max_length=2000, pattern=request_guard.STORABLE)]
FeedbackTitle = Annotated[str, Field(max_length=1000, pattern=request_guard.STORABLE)]
FeedbackAttribute = Annotated[str, Field(max_length=1000, pattern=request_guard.STORABLE)]


class SignalFeedbackCreate(BaseModel):
    article_id: int | None = None
    signal_id: int | None = None
    signal_evidence_id: int | None = None
    source_url: FeedbackLine | None = None
    signal_title: FeedbackLine | None = None
    source: FeedbackLine | None = None
    comment: FeedbackText = ""
    verdict: FeedbackLine | None = None
    reason: FeedbackText | None = None
    corrected_title: FeedbackTitle | None = None
    corrected_thesis: FeedbackText | None = None
    duplicate_of_signal_id: int | None = None
    # ОС v2: поле формы «Атрибуты сигнала»: {поле: значение строкой}, пустое значение «не менять».
    attributes: dict[str, FeedbackAttribute] | None = Field(default=None, max_length=20)


class SignalPatch(BaseModel):
    status: str | None = None
    selected_for_digest: bool | None = None
    analyst_comment: str | None = None


class IssueMaterialPatch(BaseModel):
    """Правка полей материала выпуска (#162, ADR 0006): прислано только меняемое; пустая строка у подписи и гипотезы
    стирает значение человека."""
    title: str | None = Field(default=None, max_length=500)
    # Суть одна, не длиннее 600 знаков (summary_text.MAX_CHARS): длиннее отказ 422, текст человека молча не режется.
    summary: str | None = Field(default=None, max_length=summary_text.MAX_CHARS)
    label: str | None = Field(default=None, max_length=200)
    hypothesis: str | None = Field(default=None, max_length=1000)
    picture: str | None = None  # issue_edits_store.PICTURES


class SignalReturnIn(BaseModel):
    """Поля «Отбора», которые человек вписывает, возвращая отклонённое (#132): коды справочника «Отбора»."""
    industry: str
    oilfield_relevance: str
    oilfield_application: str = ""
    signal_category: str


class ScoringCriterionIn(BaseModel):
    id: int | None = None
    name: str
    description: str | None = None
    weight: float
    # Та же ловушка, что у TagIn: явный null из БД отвергался бы 422-м.
    keywords_json: list[str] | None = None
    keywords_en_json: list[str] | None = None
    sort_order: int = 0


class TagIn(BaseModel):
    id: int | None = None
    parent_name: str | None = None
    # Надёжная связь с родителем: имя переживает переименование плохо (см. save_tags).
    parent_id: int | None = None
    original_name: str | None = None
    # Каким тег был на экране: время его последней записи (save_tags сверяет его с базой).
    updated_at: datetime | None = None
    name: str
    name_en: str | None = None
    description: str | None = None
    # `| None` ОБЯЗАТЕЛЕН, а не «на всякий случай». Значение по умолчанию срабатывает
    # только когда ключ ОТСУТСТВУЕТ; пришедший явно `null` Pydantic отвергает 422-й.
    # А приходит он всегда: в БД `negative_keywords_json` равен NULL у ВСЕХ тегов,
    # `list_enabled_tags` отдаёт `SELECT child.*` как есть, фронт возвращает то же самое:
    # и сохранение экрана «Теги» падало ЦЕЛИКОМ на каждой попытке (скрин заказчика 13.09:
    # девять строк «Input should be a valid list», input: null). Репозиторий None
    # переваривает сам (`or []`), поэтому достаточно расширить тип.
    keywords_json: list[str] | None = None
    keywords_en_json: list[str] | None = None
    negative_keywords_json: list[str] | None = None
    enabled: bool = True
    sort_order: int = 0


class ProcessRequest(BaseModel):
    article_ids: list[int] | None = None
    limit: int = 5
    offline: bool = False


class ManualArticleImportRequest(BaseModel):
    url: str
    source_id: int | None = None
    process: bool = True
    offline: bool = False


class DigestRequest(BaseModel):
    month: str
    limit: int = 20
    # Без порога (решение владельца 29.09): отметка человека, членство в выпуске, балл:
    # только порядок. С полом 60 черновик после пересчёта баллов терял бы отмеченное.
    min_score: float = 0
    max_score: float | None = None
    search: str = ""
    top_tag: str = ""


class MonthlyDigestItemIn(BaseModel):
    article_id: int
    section: str | None = None
    editor_note: str | None = None


class MonthlyDigestUpdateRequest(BaseModel):
    title: str | None = None
    status: str = "draft"
    items: list[MonthlyDigestItemIn]


class DigestExportJobRequest(BaseModel):
    month: str = ""
    export_format: str = "pdf"
    limit: int = 100
    min_score: float = 0
    max_score: float | None = None
    search: str = ""
    top_tag: str = ""


# Предел срока хранения в очистке: дальше база не считает дату и отказывает посреди удаления.
MAX_RETENTION_DAYS = 3650


class MaintenanceCleanupRequest(BaseModel):
    background_job_days: int | None = None
    export_job_days: int | None = None


class ExternalWorkerClaimRequest(BaseModel):
    worker_id: str
    queues: list[str] = []
    capabilities: list[str] = []
    max_lease_seconds: int | None = None


class ExternalWorkerLeaseRequest(BaseModel):
    lease_token: str


class ExternalWorkerPageRequest(ExternalWorkerLeaseRequest):
    # С большим запасом: самые длинные адреса находок поиска: около 300 знаков (04.11).
    url: str = Field(max_length=4096)


class ExternalWorkerProgressRequest(ExternalWorkerLeaseRequest):
    progress: float
    lease_seconds: int | None = None


class ExternalWorkerHeartbeatRequest(ExternalWorkerLeaseRequest):
    lease_seconds: int | None = None


class ExternalWorkerCompleteRequest(ExternalWorkerLeaseRequest):
    result: dict[str, Any] = {}


class ExternalWorkerFailRequest(ExternalWorkerLeaseRequest):
    error: str
    retryable: bool = True
    retry_after_seconds: int | None = None
    # Сделанная часть пакета (partial): так зависший ИИ-пакет отдаёт сторож аренды воркера.
    # Воркер до 28.09 поля не шлёт: тогда это прежний fail.
    result: dict[str, Any] | None = None


class ExternalWorkerReleaseRequest(ExternalWorkerLeaseRequest):
    reason: str = ""
    result: dict[str, Any] | None = None


class DigestSocialIn(BaseModel):
    label: str
    accent: str
    text: str


class DigestHeaderBrandingIn(BaseModel):
    brand_text: str
    brand_suffix: str
    department_text: str


class DigestHeroBrandingIn(BaseModel):
    badge: str
    headline: str
    subtitle: str
    image_url: str = ""


class DigestIssueBrandingIn(BaseModel):
    title_template: str
    title_template_with_month: str
    period_label_all: str
    preheader: str
    intro_template: str
    intro_template_with_month: str
    highlights_title: str
    news_title: str
    read_more_label: str
    empty_summary_text: str
    preview_empty_text: str


class DigestFooterBrandingIn(BaseModel):
    contact_text: str
    contact_email: str
    note: str
    socials: list[DigestSocialIn] = []


class DigestHighlightsBrandingIn(BaseModel):
    analytics_source_keywords: list[str] = []
    analytics_category_keywords: list[str] = []
    business_category_keywords: list[str] = []
    cards: list[dict[str, str]] = []


class DigestBrandingIn(BaseModel):
    header: DigestHeaderBrandingIn
    hero: DigestHeroBrandingIn
    issue: DigestIssueBrandingIn
    footer: DigestFooterBrandingIn
    highlights: DigestHighlightsBrandingIn = DigestHighlightsBrandingIn()


class AuthPayload(BaseModel):
    email: str
    password: str


class AdmitPayload(BaseModel):
    email: str
    password: str
    code: str


class UserCreate(BaseModel):
    email: str
    password: str
    role: str = "user"


class UserUpdate(BaseModel):
    role: str | None = None
    password: str | None = None


def _session_payload(user: dict[str, Any]) -> dict[str, Any]:
    """Ответ входа и проверки сессии: один у сайта и кабинета (session_info.payload)."""
    return session_info.payload(user)


@app.get("/", response_model=None)
def index() -> FileResponse:
    page = FRONTEND_DIST_DIR / "index.html"
    if not page.exists():
        raise HTTPException(status_code=404, detail="Интерфейс не собран: npm run build в frontend/")
    return FileResponse(page)


@app.get("/brand/fonts/{name}", response_model=None)
def brand_font(name: str) -> FileResponse:
    """Шрифт бренда для интерфейса: файл с сервера (brand_fonts), в сборке фронта его нет. Без сессии: им рисуется и
    экран входа. Нет файла: 404, и браузер берёт запасной шрифт из списка семейства."""
    path = brand_fonts.font_path(name)
    if path is None:
        raise HTTPException(status_code=404, detail="Not Found")
    return FileResponse(path, media_type="font/ttf", headers={"Cache-Control": "public, max-age=604800"})


@app.get(post_images.ROUTE + "/{name}", response_model=None)
def post_image(name: str) -> FileResponse:
    """Картинка поста LinkedIn, скачанная сбором (post_images). Без сессии: её грузят PDF выпуска, письмо и DOCX.
    Отдаются только файлы с именем «хэш.расширение» из папки картинок, остальное 404. Имя по хэшу содержимого: файл
    не меняется, его можно держать в кэше сколько угодно."""
    path = post_images.file_for(name)
    if path is None:
        raise HTTPException(status_code=404, detail="Not Found")
    return FileResponse(path, media_type=post_images.media_type(name),
                        headers={"Cache-Control": "public, max-age=31536000, immutable",
                                 "X-Content-Type-Options": "nosniff"})


def _set_session_cookie(response: Response, session_token: str) -> None:
    response.set_cookie(
        key=config.AUTH_COOKIE_NAME,
        value=session_token,
        httponly=True,
        secure=config.AUTH_COOKIE_SECURE,
        samesite="lax",
        max_age=config.AUTH_SESSION_DAYS * 24 * 60 * 60,
    )


@app.get("/api/auth/me")
def auth_me(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return _session_payload(user)


@app.get("/api/auth/options")
def auth_options() -> dict[str, Any]:
    """Без входа: открыта ли регистрация. Экран входа показывает ссылку «Зарегистрируйтесь» только при открытой."""
    return {"self_registration": config.AUTH_ALLOW_SELF_REGISTRATION}


def _client_ip(request: Request) -> str | None:
    """Адрес клиента для лимитов входа (auth_limits.client_address): uvicorn ставит его по X-Forwarded-For от Caddy."""
    return auth_limits.client_address(request.client.host if request.client else None)


def _too_many(exc: auth_limits.Refused) -> HTTPException:
    return HTTPException(status_code=429, detail=exc.detail, headers={"Retry-After": str(exc.retry_after)})


def _sign_in(kind: auth_limits.SignInKind, payload: AuthPayload | AdmitPayload,
             request: Request) -> tuple[dict[str, Any], int]:
    """Вход и шаг кода: лимиты и пароль (auth_limits.authenticate). Сверх лимита 429, неверный пароль 401; верный:
    учётка и номер попытки, итог которой пишет вызывающий."""
    try:
        user, attempt = auth_limits.authenticate(kind, _client_ip(request), payload.email, payload.password)
    except auth_limits.Refused as exc:
        raise _too_many(exc) from None
    if user is None:
        raise HTTPException(status_code=401, detail="Неверный email или пароль")
    return user, attempt


@app.post("/api/auth/register")
def auth_register(payload: AuthPayload, request: Request) -> dict[str, Any]:
    """Самостоятельная регистрация (снова открыта 16.11, ворота: код допуска #113). Учётка с ролью user, без
    допуска и с пометкой self_registered; сессии нет, ответ «нужен код допуска». С одного адреса не больше
    AUTH_REGISTER_PER_IP_HOUR заявок в час (auth_limits), слабый пароль не принимается."""
    if not config.AUTH_ALLOW_SELF_REGISTRATION:
        # Регистрацию закрыли флагом (по умолчанию она открыта, решение владельца 16.11). Учётки
        # заводит администратор: экран «Пользователи» или CLI create-user. 403, а не 404: путь
        # существует, просто выключен, и честный код помогает разобраться при настройке.
        raise HTTPException(status_code=403, detail="Регистрация закрыта, обратитесь к администратору")
    email = auth.normalize_email(payload.email)
    if not auth.validate_email(email):
        raise HTTPException(status_code=400, detail="Некорректный email")
    problem = auth.password_problem(payload.password, email)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    try:
        auth_limits.record_registration(_client_ip(request), email)
    except auth_limits.Refused as exc:
        raise _too_many(exc) from None
    try:
        # Роль всегда user: другие поля запроса модель AuthPayload отбрасывает.
        user = repository.register_user(email, payload.password, config.AUTH_SELF_REGISTRATION_PER_HOUR)
    except repository.RegistrationsCapped as exc:
        raise _too_many(auth_limits.Refused(auth_limits.REGISTRATIONS_CAPPED, exc.retry_after)) from None
    except repository.UserExists:
        # Честный ответ: скрыть занятую почту без подтверждения почты письмом нельзя (вход тем же паролем всё
        # равно отличит), а владелец, чью почту заняли, должен узнать об этом сразу. Учётка не меняется.
        raise HTTPException(status_code=409,
                            detail="Учётка с этой почтой уже есть: войдите или обратитесь к администратору")
    try:
        notice = admission.request_code(user)
    except Exception:  # noqa: BLE001 - учётка заведена; код выдаст следующий вход с паролем
        logger.exception("admission: код новой учётке №%s не выдан", user["id"])
        notice = admission.REQUIRED_ASK
    return _admission_required(notice)


@app.post("/api/auth/login")
def auth_login(payload: AuthPayload, request: Request, response: Response) -> dict[str, Any]:
    user, attempt = _sign_in(auth_limits.LOGIN, payload, request)
    auth_limits.finish_sign_in(attempt, auth_limits.OK)
    return _login_or_admission(user, response)


@app.post("/api/auth/admit")
def auth_admit(payload: AdmitPayload, request: Request, response: Response) -> dict[str, Any]:
    """Шаг «код допуска» (#113): почта, пароль и код одним запросом: допуск и сессия. Неверный код идёт в лимит
    адреса, почту не закрывает: у кода свой счёт попыток."""
    user, attempt = _sign_in(auth_limits.ADMIT, payload, request)
    try:
        admission.redeem(int(user["id"]), payload.code)
    except admission.AdmissionRefused as exc:
        auth_limits.finish_sign_in(attempt, auth_limits.BAD_CODE)
        raise HTTPException(status_code=400, detail=str(exc))
    auth_limits.finish_sign_in(attempt, auth_limits.OK)
    session_token = repository.create_user_session(int(user["id"]))
    _set_session_cookie(response, session_token)
    return _session_payload(user)


def _admission_required(notice: str) -> dict[str, Any]:
    return {"ok": False, "admission_required": True, "detail": notice}


def _login_or_admission(user: dict[str, Any], response: Response) -> dict[str, Any]:
    """Допущенной учётке: сессия. Недопущенной: «нужен код допуска» без сессии (200, а не
    отказ: пароль верный, экран входа переходит к шагу кода); код выдаётся и уходит подтверждающим."""
    if not admission.is_admitted(int(user["id"])):
        return _admission_required(admission.request_code(user))
    session_token = repository.create_user_session(int(user["id"]))
    _set_session_cookie(response, session_token)
    return _session_payload(user)


@app.post("/api/auth/logout")
def auth_logout(
    response: Response,
    session_token: str | None = Cookie(default=None, alias=config.AUTH_COOKIE_NAME),
) -> dict[str, Any]:
    if session_token:
        repository.delete_user_session(session_token)
    response.delete_cookie(config.AUTH_COOKIE_NAME)
    return {"ok": True}


@app.get("/api/users")
def list_users_endpoint(user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return {"users": [_clean(u) for u in repository.list_users()]}


@app.post("/api/users")
def create_user_endpoint(payload: UserCreate, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    email = auth.normalize_email(payload.email)
    if not auth.validate_email(email):
        raise HTTPException(status_code=400, detail="Некорректный email")
    problem = auth.password_problem(payload.password, email)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    try:
        created = repository.create_user(email, payload.password, payload.role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "user": _clean(created)}


@app.patch("/api/users/{user_id}")
def update_user_endpoint(
    user_id: int,
    payload: UserUpdate,
    user: dict[str, Any] = Depends(require_admin),
    session_token: str | None = Cookie(default=None, alias=config.AUTH_COOKIE_NAME),
) -> dict[str, Any]:
    target = repository.get_user_by_id(user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    only_theirs = config.EXCHANGE_JOURNAL_USER_IDS | config.MAC_COLLECTOR_USER_IDS
    if payload.password is not None and int(user["id"]) != user_id and user_id in only_theirs:
        # Сменить чужой пароль значит войти под чужой учёткой, а этой открыто закрытое остальным администраторам.
        raise HTTPException(status_code=403, detail="Пароль этой учётки меняет только её владелец")
    # Пароль проверяется до любых изменений: отказ по паролю не должен оставить сменённую роль.
    problem = (auth.password_problem(payload.password, str(target.get("email") or ""))
               if payload.password is not None else None)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    if payload.role is not None:
        try:
            repository.set_user_role(user_id, payload.role if payload.role in ("admin", "user") else "user")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
    if payload.password is not None:
        repository.set_user_password(user_id, payload.password)
        if int(user["id"]) != user_id:
            # Чужой пароль сменён, под ним мог войти кто угодно: снова через код допуска (#113).
            admission.revoke(user_id)
        else:
            admission.after_own_password_change(user_id, keep_session=session_token)
    return {"ok": True, "user": _clean(repository.get_user_by_id(user_id))}


@app.delete("/api/users/{user_id}")
def delete_user_endpoint(user_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    target = repository.get_user_by_id(user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if int(user["id"]) == user_id:
        raise HTTPException(status_code=400, detail="Нельзя удалить собственную учётную запись")
    try:
        repository.delete_user(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"ok": True}


@app.get("/api/health")
def health() -> dict[str, Any]:
    with get_connection() as conn:
        article_count = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    return {"ok": True, "articles": article_count}


@app.get("/api/readiness")
def readiness(viewer: dict[str, Any] | None = Depends(optional_user)) -> JSONResponse:
    """Готовность к работе. Без входа только ok и код (защита входа 16.11.2026): список таблиц и задачи видит
    администратор, текст ошибки базы уходит в журнал сервера. Опрашивать здоровье: /api/health (так делают проверка
    здоровья compose и скрипты выката), readiness ими не читается."""
    try:
        payload = readiness_check()
    except Exception:  # noqa: BLE001 - readiness must return a clear 503 payload
        logger.exception("readiness: проверка не прошла")
        return JSONResponse(status_code=503, content={"ok": False})
    status_code = 200 if payload["ok"] else 503
    if (viewer or {}).get("role") != "admin":
        return JSONResponse(status_code=status_code, content={"ok": bool(payload["ok"])})
    return JSONResponse(status_code=status_code, content=_clean(payload))


@app.get("/api/articles")
def list_articles(
    search: str | None = None,
    source: str | None = None,
    tag: str | None = None,
    status: str | None = None,
    language: str | None = None,
    min_score: float | None = None,
    max_score: float | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    sort: str = Query("score_desc", pattern="^(date_desc|score_desc|score_asc)$"),
    changed_only: bool = False,
    limit: int = Query(1000, ge=1, le=5000),
    month: str | None = Query(None, pattern=feed_window.MONTH_PATTERN),
    user: dict[str, Any] = Depends(require_user),
) -> list[dict[str, Any]]:
    # Окно месяца (ADR 0001, п. 6): без `month`: открытые месяцы, с `month`: один
    # месяц, прошлый открывается архивом только на просмотр. Для всех ролей одинаково.
    clauses = [feed_window.current(month).sql("a")]
    params: list[Any] = []
    if search:
        # Ищем по тому, ЧТО ЧЕЛОВЕК ВИДИТ, и по тегу. Раньше было два расхождения:
        # (1) поиск шёл по a.title, а на экране COALESCE(c.title_ru, a.title): русский
        #     заголовок иностранной статьи поиском НЕ находился;
        # (2) теги в поиск не входили вовсе: набрать «Бурение» и получить статьи этого
        #     направления было нельзя, хотя в сборщике дайджеста такой поиск уже есть
        #     (repository.digest_candidates). Два разных поиска в двух файлах.
        # Требование владельца 12.09: теги влияют и на парсинг, и на выдачу. С 08.11 вместо тега статьи тема её
        # публикации (repository.publication_joins: тема сигнала ленты, у статьи без него прежний тег).
        clauses.append(
            "LOWER("
            "COALESCE(c.title_ru, '') || ' ' || a.title || ' ' "
            "|| COALESCE(a.raw_text, '') || ' ' || COALESCE(c.summary, '') || ' ' "
            "|| COALESCE(pub.tag_name, '') || ' ' || COALESCE(pub.parent_tag_name, '')"
            ") LIKE %s"
        )
        params.append(f"%{search.lower()}%")
    if source:
        clauses.append("s.name = %s")
        params.append(source)
    if tag:
        clauses.append("(pub.tag_name = %s OR pub.parent_tag_name = %s)")
        params.extend([tag, tag])
    if status:
        clauses.append(f"{marks.article_status_sql()} = %s")
        params.append(status)
    elif not changed_only:
        # Пометка «Шум»/«Дубликат» это «убрать с глаз», и она обязана убирать.
        # Раньше лента не фильтровала статусы вообще, поэтому помеченное продолжало
        # висеть у того, кто его пометил (замер 24.07: 104 таких статьи в ленте).
        # Отметка общая (#111): «шум», поставленный одним, прячет статью у всех. Явный
        # фильтр по статусу и вкладка «Со статусом»
        # (changed_only) по-прежнему показывают помеченное: иначе его не пересмотреть.
        # `archive` добавлен 12.09: он перестал быть пустым счётчиком и означает
        # «отработано, с глаз долой»: в том числе после снятия статьи из дайджеста.
        clauses.append(f"{marks.article_status_sql()} NOT IN ('noise', 'duplicate', 'archive')")
    if changed_only:
        clauses.append(f"{marks.article_status_sql()} <> 'new'")
    if language:
        clauses.append("a.language = %s")
        params.append(language)
    if min_score is not None:
        # Ещё НЕ оценённые статьи (у публикации нет балла: «Карточка» не ответила, у статьи без сигнала нет строки в
        # article_scores) не «низкобалльные»:
        # балла у них попросту нет, и COALESCE(...,0) выдавал бы за 0, отсекая свежий приток
        # порогом. Порог применяем только к УЖЕ оценённым: иначе новые статьи исчезают из
        # ленты до прохода ИИ и она выглядит замороженной. Тот же принцип, что строкой ниже
        # для c.relevant IS NULL: необработанное не прячем.
        clauses.append("(pub.total_score IS NULL OR pub.total_score >= %s)")
        params.append(min_score)
    if max_score is not None:
        clauses.append("COALESCE(pub.total_score, 0) <= %s")
        params.append(max_score)
    if date_from:
        clauses.append("COALESCE(a.published_at::date, a.collected_at::date) >= %s")
        params.append(date_from)
    if date_to:
        clauses.append("COALESCE(a.published_at::date, a.collected_at::date) <= %s")
        params.append(date_to)
    # Базовая видимость: одно условие с её счётчиками, архивом и сборщиком выпуска
    # (отсев «Отбором» и гейтом до него, помеченное на удаление, архивный источник, перепечатка): иначе цифры
    # над лентой расходятся с ней самой (23.09: 2 205 против 1 934). См. feed_window.visible_sql.
    clauses.append(feed_window.visible_sql())
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    order_by = {
        "date_desc": "a.published_at DESC NULLS LAST, COALESCE(pub.total_score, 0) DESC, a.id DESC",
        "score_asc": "COALESCE(pub.total_score, 0) ASC, a.published_at DESC NULLS LAST, a.id DESC",
        "score_desc": "COALESCE(pub.total_score, 0) DESC, a.published_at DESC NULLS LAST, a.id DESC",
    }[sort]
    params.append(limit)

    with get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        # Тема, балл, подпись и разбивка берутся у публикации ленты (repository.publication_joins): у статьи с сигналом
        # ленты его, как на бизнес-ленте, у статьи без сигнала прежние тег и балл. Пояснения тега и балла
        # (tag_rationale, score_explanation) и решение гейта остаются историей статьи, как раньше.
        cur.execute(
            f"""
            SELECT a.id, COALESCE(c.title_ru, a.title) AS title, a.url, a.language, length(a.raw_text) AS raw_text_chars,
                   a.published_at,
                   a.collected_at, a.text_truncated, s.name AS source_name,
                   COALESCE(c.summary, '') AS summary,
                   {marks.article_status_sql()} AS status,
                   c.relevant, c.relevance_reason,
                   ({marks.article_status_sql()} = 'digest') AS selected_for_digest,
                   pub.total_score, pub.score_band, sc.explanation AS score_explanation,
                   pub.tag_name, pub.parent_tag_name,
                   at.confidence AS tag_confidence, at.rationale AS tag_rationale
            FROM articles a
            JOIN sources s ON s.id = a.source_id
            {marks.article_mark_join()}
            LEFT JOIN article_cards c ON c.article_id = a.id
            {repository.publication_joins('a')}
            {where}
            ORDER BY {order_by}
            LIMIT %s
            """,
            params,
        )
        rows = cur.fetchall()
        score_items = _score_items_by_article(conn, [row["id"] for row in rows])
    payloads = [_article_payload(row) for row in rows]
    for payload in payloads:
        payload["score_items"] = score_items.get(payload["id"], [])
    return payloads


@app.get("/api/stats")
def dashboard_stats(
    month: str | None = Query(None, pattern=feed_window.MONTH_PATTERN),
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    """Счётчики ленты: по тому же окну месяца, что и сама лента.

    Иначе плитки считали бы всю базу (31 тыс.), а лента показывала бы сентябрь
    (2 тыс.), и цифры над лентой перестали бы с ней сходиться. `window` сообщает
    фронту открытые месяцы и признак архива «только просмотр».
    """
    window = feed_window.current(month)
    payload = repository.dashboard_stats(window=window)
    payload["window"] = window.describe()
    return _clean(payload)


@app.get("/api/feed-window")
def feed_window_months(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Открытые месяцы ленты и прошлые месяцы для переключателя «Архив» (с числом статей). Пока открыт и прошлый месяц,
    ещё и следующий выпуск: сколько материалов на него уже отмечено (тот же состав, что у выгрузки) и с какого дня
    экран «Дайджест» его соберёт (LOW-5 ревью PR #155)."""
    window = feed_window.current()
    payload = {**window.describe(), "archive": repository.feed_archive_months(window)}
    opens_on = window.next_issue_opens_on
    if opens_on is not None:
        month = window.open_months[-1]
        composition = repository.issue_composition(month)
        payload["next_issue"] = {"month": month, "opens_on": opens_on.isoformat(),
                                 "materials": len(composition["article_ids"]) + len(composition["signal_ids"])}
    return _clean(payload)


@app.patch("/api/articles/{article_id}")
def update_article(article_id: int, patch: ArticlePatch, user: dict[str, Any] = Depends(require_user),
                   x_oiltech_place: str | None = Header(default=None)) -> dict[str, Any]:
    return _update_article(article_id, patch, user, place=interest.place_of(user, x_oiltech_place))


def _update_article(article_id: int, patch: ArticlePatch, user: dict[str, Any], *, place: str,
                    signal_id: int | None = None) -> dict[str, Any]:
    """Отметка статьи. Её зовёт и «в дайджест» у сигнала ленты (update_signal): тогда номер сигнала для события
    интереса передаёт он."""
    # Статус и выбор в дайджест: общая отметка (#111). selected_for_digest сводится к статусу.
    target_status = patch.status
    if target_status is None and patch.selected_for_digest is not None:
        # Снятие из дайджеста ведёт в `archive` (решение владельца 12.09; раньше был
        # `review`, который ничего не делал). `archive` теперь скрывает статью из ленты.
        target_status = "digest" if patch.selected_for_digest else "archive"
    with get_connection() as conn:
        row = conn.execute(
            f"SELECT {feed_window.period_month_sql('a')} FROM articles a WHERE a.id = %s",
            (article_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Article not found")
    # Архив: только просмотр (решение владельца 23.09): статус и «в дайджест» у статьи
    # прошлого месяца не меняются ни из интерфейса, ни прямым запросом. Ради этого и
    # сделан зазор до FEED_ROLLOVER_DAY: выпуск собирается, пока прошлый месяц виден.
    window = feed_window.current()
    if not window.is_open(row[0]):
        closed = feed_window.month_label(feed_window.parse_month(row[0]))
        raise HTTPException(
            status_code=409,
            detail=(
                f"Статья относится к архиву за {closed}. Архив открыт только для просмотра: "
                "статус и отметку «в дайджест» у статей прошлых месяцев менять нельзя."
            ),
        )
    previous = marks.set_article_mark(
        article_id, status=target_status, analyst_comment=patch.analyst_comment, user_id=int(user["id"]),
    )
    # Журнал обратной связи. До 12.09 таблица signal_feedback_events была мёртвой:
    # писала в неё ОДНА CLI-команда, которую никто не звал, а боевой путь пометки:
    # вот этот эндпоинт: не писал вовсе. Поэтому на вопрос заказчика «я всё что
    # выделил как шум, он на этом обучился?» честный ответ был «обучаться не на чем».
    # Прежний статус возвращает сама запись: в отметке одна строка на статью, истории
    # переходов там нет, после UPDATE прежнее значение уже не достать.
    event = {
        "noise": "marked_noise",
        "duplicate": "marked_duplicate",
        "digest": "added_to_digest",
    }.get(target_status or "", "status_changed")
    try:
        if target_status is not None:
            repository.record_signal_feedback_event(
                article_id, event, user_id=int(user["id"]),
                old_value=previous, new_value=target_status,
                comment=patch.analyst_comment,
            )
        elif patch.analyst_comment:
            repository.record_signal_feedback_event(
                article_id, "comment_added", user_id=int(user["id"]),
                comment=patch.analyst_comment,
            )
    except Exception:  # noqa: BLE001
        # Журнал не должен ронять саму пометку: потерять событие: неприятно,
        # не дать человеку пометить статью: хуже.
        logger.exception("не удалось записать событие обратной связи article_id=%s", article_id)
    if target_status == "digest":
        interest.record(int(user["id"]), "digest_mark", place, signal_id=signal_id)
    return {"ok": True}


@app.get("/api/sources")
def list_sources(
    search: str | None = None,
    limit: int = Query(300, ge=1, le=1000),
    user: dict[str, Any] = Depends(require_user),
) -> list[dict[str, Any]]:
    return [_clean(row) for row in repository.list_sources(search=search, limit=limit)]


@app.get("/api/source-health")
def source_health(
    # Экран порог не передаёт: без него отчёт берёт config.SOURCE_STALE_DAYS.
    stale_days: int | None = Query(None, ge=1, le=30),
    limit: int = Query(500, ge=1, le=1000),
    verdict: str | None = Query(None, pattern=f"^({'|'.join(repository.SOURCE_HEALTH_VERDICTS)})$"),
    user: dict[str, Any] = Depends(require_user),
) -> list[dict[str, Any]]:
    return [_clean(row) for row in repository.source_health_report(stale_days=stale_days, limit=limit, verdict=verdict)]


@app.post("/api/sources")
def create_source(payload: SourceCreate, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    # Пользователь вставляет просто ссылку, система пробует к ней КАЖДУЮ стратегию:
    # RSS-ленту (и проверяет, что она не мёртвая), обычный запрос, браузер; если с
    # РФ-ядра сайт закрыт: ставит сбор через зарубежный воркер. До 18.09 здесь был
    # только поиск RSS, а без него, молча `request` по введённому адресу: так
    # заводились источники, не давшие ни одной статьи никогда. RSS, переданный явно,
    # берётся как есть.
    site_url = (payload.url or payload.rss_url or "").strip()
    rss_url = (payload.rss_url or "").strip()
    # Битый адрес и адрес во внутренней сети: понятный отказ. Проба приняла бы их ответ ERR за блокировку с РФ-ядра и
    # завела бы источник включённым через зарубежный воркер.
    for address in filter(None, (site_url, rss_url)):
        if normalize.is_broken_url(address):
            raise HTTPException(status_code=400, detail=f"Адрес не разобрать: {address[:200]}")
        if public_net.is_internal_url(address):
            raise HTTPException(status_code=400, detail="Адрес сайта во внутренней сети: такой источник не собирается")
    # Страница LinkedIn (компания или профиль): без пробы сайта, посты отдаёт сервис Apify.
    if not rss_url and linkedin_posts.page_from_url(site_url) is not None:
        try:
            added = linkedin_store.add_page(site_url, name=payload.name, priority=payload.priority,
                                            category=payload.category)
        except linkedin_store.PageExists as exc:
            raise HTTPException(status_code=409, detail=f"Страница LinkedIn уже заведена: #{exc.existing['id']} "
                                                        f"{exc.existing['name']}") from None
        return {"ok": True, "id": added["id"], "rss_url": None, "parse_strategy": linkedin_posts.STRATEGY,
                "listing_url": added["url"], "network_region": "auto", "enabled": True, "probe": None}
    parse_strategy, listing_url, network_region, enabled, probe = "rss", None, "auto", True, None
    if not rss_url and site_url:
        probe = probe_strategies(site_url)
        chosen = probe.get("chosen")
        if chosen:
            parse_strategy = chosen["parse_strategy"]
            rss_url = chosen.get("rss_url") or ""
            listing_url = chosen.get("listing_url")
            network_region = chosen.get("network_region") or "auto"
        else:
            # Сайт открылся, но статей не дала ни одна стратегия. Заводим выключенным:
            # включённый он опрашивался бы вечно впустую. Настроить селектор и
            # включить: руками, отчёт перебора в ответе.
            parse_strategy, listing_url, enabled = "request", site_url, False
    source_id = repository.add_rss_source(
        name=payload.name,
        rss_url=rss_url,
        url=site_url or rss_url,
        priority=payload.priority,
        category=payload.category,
        update_frequency=payload.update_frequency,
        parse_strategy=parse_strategy,
    )
    repository.set_source_collection(source_id, listing_url=listing_url, network_region=network_region,
                                     enabled=enabled)
    return {"ok": True, "id": source_id, "rss_url": rss_url or None, "parse_strategy": parse_strategy,
            "listing_url": listing_url, "network_region": network_region, "enabled": enabled,
            "probe": _clean(probe) if probe else None}


@app.post("/api/articles/import")
def import_article_by_url(
    payload: ManualArticleImportRequest,
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    try:
        imported = import_manual_article(payload.url, explicit_source_id=payload.source_id)
    except ManualImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    response: dict[str, Any] = {
        "ok": True,
        "article": {
            "id": imported.article_id,
            "source_id": imported.source_id,
            "source_name": imported.source_name,
            "duplicate": imported.duplicate,
            "title": imported.title,
            "fetch_method": imported.fetch_method,
            "full_text_status": imported.full_text_status,
            "full_text_method": imported.full_text_method,
            "full_text_chars": imported.full_text_chars,
        },
    }
    if not payload.process:
        return response

    decision = network_policy.route_ai_processing()
    job = background_jobs.enqueue(
        "process_articles",
        {
            "article_ids": [imported.article_id],
            "limit": 1,
            "offline": bool(payload.offline),
        },
        user_id=int(user["id"]),
        queue_name=decision.queue_name,
        execution_region=decision.execution_region,
        capability=decision.capability,
    )
    response["job"] = _job_payload(job)
    return response


@app.patch("/api/sources/{source_id}")
def update_source(source_id: int, patch: SourcePatch, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    updates = patch.model_dump(exclude_unset=True)
    if not updates:
        return {"ok": True}
    allowed = {
        "enabled",
        "url",
        "rss_url",
        "parse_strategy",
        "update_frequency",
        "listing_url",
        "listing_strategy",
        "listing_selector",
        "article_link_selector",
        "article_date_selector",
        "network_region",
        "network_profile",
    }
    fields = [key for key in updates if key in allowed]
    if not fields:
        return {"ok": True}
    values = [updates[field] for field in fields]
    set_clause = ", ".join(f"{field} = %s" for field in fields)
    with get_connection() as conn:
        row = conn.execute("SELECT network_region FROM sources WHERE id = %s FOR UPDATE", (source_id,)).fetchone()
        if row is not None and not mac_collector.may_edit(user, {"network_region": row[0]}, updates):
            raise HTTPException(status_code=403, detail="Этот сайт открывает компьютер владельца программы «Добор новостей»: "
                                                        "адрес и разбор источника меняет только он")
        cur = conn.execute(
            f"UPDATE sources SET {set_clause}, updated_at = now() WHERE id = %s RETURNING id",
            [*values, source_id],
        )
        if cur.fetchone() is None:
            raise HTTPException(status_code=404, detail="Source not found")
        conn.commit()
    return {"ok": True}


@app.post("/api/sources/{source_id}/archive")
def archive_source(source_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Убрать источник из работы: перестать опрашивать И убрать его статьи из ленты.

    Требование заказчика 12.09 («выключаем источник: не парсится больше, уходит в архив,
    его статьи уходят из выборки»). Жёсткого DELETE намеренно нет: articles.source_id
    ссылается на sources БЕЗ ON DELETE, поэтому удаление источника со статьями Postgres
    просто отклонит, а каскад уничтожил бы корпус и историю ИИ-затрат. Архив обратим.
    """
    with get_connection() as conn:
        cur = conn.execute(
            "UPDATE sources SET archived_at = now(), enabled = FALSE, updated_at = now() "
            "WHERE id = %s RETURNING id, name",
            (source_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Source not found")
        conn.commit()
    return {"ok": True, "id": row[0], "name": row[1], "archived": True}


@app.post("/api/sources/{source_id}/unarchive")
def unarchive_source(source_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Вернуть источник из архива. Включать сбор НЕ начинаем: это отдельное решение."""
    with get_connection() as conn:
        cur = conn.execute(
            "UPDATE sources SET archived_at = NULL, updated_at = now() WHERE id = %s RETURNING id, name",
            (source_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Source not found")
        conn.commit()
    return {"ok": True, "id": row[0], "name": row[1], "archived": False}


@app.post("/api/sources/{source_id}/scrape")
def scrape_source(
    source_id: int,
    background: bool = False,
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    source = repository.get_source(source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    strategy = source.get("parse_strategy")
    if strategy not in {"request", "playwright"}:
        raise HTTPException(status_code=400, detail="Скраппер доступен только для request/playwright-источников")
    if network_policy.collected_on_mac(source):
        raise HTTPException(status_code=409, detail="Серверу этот сайт отказывает, его страницы приносит программа "
                                                    "«Добор новостей»")
    if background:
        decision = network_policy.route_source_task(source, task_kind="scrape")
        job = background_jobs.enqueue(
            "scrape_source",
            {"source_id": source_id},
            user_id=int(user["id"]),
            queue_name=decision.queue_name,
            execution_region=decision.execution_region,
            capability=decision.capability,
        )
        return {"ok": True, "job": _job_payload(job)}
    stats = playwright_parser.parse_source(source) if strategy == "playwright" else request_parser.parse_source(source)
    return {"ok": True, "stats": _clean(stats)}


@app.get("/api/sources/{source_id}/diagnose")
def diagnose_source_endpoint(
    source_id: int,
    limit: int = Query(5, ge=1, le=20),
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    source = repository.get_source(source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    return _clean(diagnose_source(source, limit=limit))


@app.post("/api/sources/{source_id}/diagnose")
def diagnose_source_with_overrides(
    source_id: int,
    patch: SourcePatch,
    limit: int = Query(5, ge=1, le=20),
    background: bool = False,
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    source = repository.get_source(source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    overrides = patch.model_dump(exclude_unset=True)
    if background:
        decision = network_policy.route_source_task({**source, **overrides}, task_kind="diagnose")
        job = background_jobs.enqueue(
            "diagnose_source",
            {"source_id": source_id, "overrides": overrides, "limit": limit},
            user_id=int(user["id"]),
            queue_name=decision.queue_name,
            execution_region=decision.execution_region,
            capability=decision.capability,
        )
        return {"ok": True, "job": _job_payload(job)}
    return _clean(diagnose_source({**source, **overrides}, limit=limit))


@app.get("/api/tags")
def list_tags(user: dict[str, Any] = Depends(require_user)) -> list[dict[str, Any]]:
    return [_clean(row) for row in repository.list_enabled_tags()]


@app.put("/api/tags")
def save_tags(items: list[TagIn], user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    try:
        result = repository.save_tags([i.model_dump() for i in items])
    except ValueError as exc:
        # Разорванная связь родитель-подтег, не 500, а внятный отказ: сохранение целиком
        # отменяется, дерево остаётся прежним.
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, **result}


@app.delete("/api/tags/{tag_id}")
def delete_tag(tag_id: int, seen: datetime | None = None,
               user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    try:
        repository.delete_tag(tag_id, seen)
    except ValueError as exc:
        # Служебный тег-приёмник или тег, который изменили, пока висело окно подтверждения: объясняем, а не 500.
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True}


# --- Группы компаний: «дочка → мать» (решение владельца 20.10; до 22.11 экран «Дочерние общества») ---
# Список «дочка → мать» для фильтра «всё про компанию»: ведут на экране, правка действует без выката.
# Проверки и разбор вставки: company_parents.py, база: db/company_parents_repo.py.
# Одна ли это компания: правило фильтра (signal_card_filters.company_rule), берётся раз на запрос.


class CompanyParentIn(BaseModel):
    # Длины здесь только ограничивают запрос; понятный отказ по длине имени даёт company_parents.check_pair.
    child_name: str = Field(max_length=1000)
    parent_name: str = Field(max_length=1000)
    note: str | None = Field(default=None, max_length=2000)


class CompanyParentsImportIn(BaseModel):
    text: str = Field(max_length=company_parents.MAX_TEXT)
    apply: bool = False


@app.get("/api/company-parents")
def list_company_parents(user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Список и подсказки формы: names, имена участников карточек (справочник экран берёт сам)."""
    return {"pairs": [_clean(row) for row in company_parents_repo.list_rows()], "names": repository.participant_names()}


@app.post("/api/company-parents")
def add_company_parent(payload: CompanyParentIn, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Добавить пару «дочка → мать»; отказ: 400 с причиной (company_parents.checked_row, как у вставки списком)."""
    with company_parents_repo.editing() as edit:
        row = company_parents.checked_row(payload.child_name, payload.parent_name, payload.note, edit.pairs(),
                                          signal_card_filters.company_rule().same)
        if row["problem"]:
            raise HTTPException(status_code=400, detail=row["problem"])
        saved = edit.add([row], user_id=int(user["id"]))[0]
    return {"ok": True, "pair": _clean({**saved, "created_by_email": user.get("email")})}


@app.delete("/api/company-parents/{pair_id}")
def delete_company_parent(pair_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    if not company_parents_repo.delete(pair_id):
        raise HTTPException(status_code=404, detail="Связь не найдена")
    return {"ok": True}


@app.post("/api/company-parents/import")
def import_company_parents(
    payload: CompanyParentsImportIn, user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Вставка списком «дочка; мать»: без apply только разбор строк, в базу ничего. С apply: все строки одной
    транзакцией, если ни в одной нет ошибки; иначе 400 с тем же разбором (и message), ничего не записано."""
    if not payload.apply:
        return company_parents.paste_answer(_company_parent_lines(payload.text, company_parents_repo.pairs()),
                                            applied=False)
    with company_parents_repo.editing() as edit:
        lines = _company_parent_lines(payload.text, edit.pairs())
        refused = company_parents.paste_answer(lines, applied=False)
        if refused["problems"]:
            raise HTTPException(status_code=400, detail={
                **refused, "message": f"Ничего не записано: строк с ошибками {refused['problems']} из {len(lines)}"})
        edit.add(lines, user_id=int(user["id"]))
    return company_parents.paste_answer(lines, applied=True)


def _company_parent_lines(text: str, pairs: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """Разбор вставки (company_parents.parse_lines); пустая или слишком длинная вставка: 400 с причиной."""
    try:
        return company_parents.parse_lines(text, pairs, signal_card_filters.company_rule().same)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class CompanyDescriptionIn(BaseModel):
    text: str = Field(max_length=4000)


def _require_hypothesis_section() -> None:
    """Раздел «Гипотеза для Компании» выключен (config.ISSUE_HYPOTHESIS_ENABLED, решение владельца 22.11): его пути
    отвечают 403, как закрытая регистрация: путь есть, просто выключен."""
    if not config.ISSUE_HYPOTHESIS_ENABLED:
        raise HTTPException(status_code=403, detail="Раздел «Гипотеза для Компании» выключен")


@app.get("/api/company-description")
def get_company_description(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Описание Компании для агента гипотезы (#162): текст, кто и когда правил, прежние правки. Читает любая допущенная
    учётка, правят права как у тегов (ADR 0004). Нужно только разделу гипотезы: выключенный отвечает 403."""
    _require_hypothesis_section()
    return _clean(company_description_store.current())


@app.put("/api/company-description")
def save_company_description(payload: CompanyDescriptionIn,
                             user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Новая версия описания Компании; уже написанные гипотезы она не пересчитывает (#163). Раздел гипотезы выключен:
    403."""
    _require_hypothesis_section()
    text = "\n".join(line.rstrip() for line in payload.text.strip().splitlines())
    return _clean(company_description_store.save(text, user_id=int(user["id"])))


@app.get("/api/scoring-criteria")
def list_scoring_criteria(
    profile: str = Query(ARTICLE_SCORING_PROFILE),
    user: dict[str, Any] = Depends(require_user),
) -> list[dict[str, Any]]:
    """Критерии профиля: вкладки экрана «Скоринг» (сессия G). Без параметра, business:
    старый бандл фронта профилей не знает и работает с набором ленты, как раньше."""
    try:
        rows = repository.list_enabled_scoring_criteria(profile)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return [_clean(row) for row in rows]


@app.put("/api/scoring-criteria")
def save_scoring_criteria(
    items: list[ScoringCriterionIn],
    profile: str = Query(ARTICLE_SCORING_PROFILE),
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    try:
        result = repository.save_scoring_criteria([i.model_dump() for i in items], profile=profile)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, **result}


@app.delete("/api/scoring-criteria/{criterion_id}")
def delete_scoring_criterion(criterion_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    try:
        repository.delete_scoring_criterion(criterion_id)
    except ValueError as exc:
        # Удаление, ломающее сумму весов, обрушило бы всю стадию скоринга.
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True}


class FeedbackIn(BaseModel):
    article_id: int | None = None
    source_id: int | None = None
    reason: str | None = None
    usefulness: int | None = None
    translation: int | None = None
    source_quality: int | None = None
    comment: str | None = None


@app.get("/api/feedback/reasons")
def feedback_reasons(target: str = Query("article", pattern="^(article|source)$"),
                     user: dict[str, Any] = Depends(require_user)) -> list[dict[str, str]]:
    """Словарь быстрых причин. Фронт не хранит свою копию: иначе списки разойдутся,
    как уже разошлись четыре независимых списка статусов статьи.

    `target=source`: для ОС по источнику: без причин про сам сигнал («Не тот блок»).
    Какая причина к чему применима, решает сервер: он же отбивает её при сохранении."""
    # Формулировки заказчика (13.09): «пару моментов, чтобы придать более официальный
    # статус платформы». Платформа выходит на корпоративный портал заказчика, и разговорный
    # тон («Уже было», «Годный сигнал») там неуместен.
    labels = {
        "off_topic": "Не соответствует тематике",
        "incomplete_text": "Неполный материал",
        "duplicate": "Повторный сигнал",
        "bad_translation": "Некорректный перевод",
        "bad_source": "Низкое качество источника",
        "good": "Ценный сигнал",
        # Встреча с заказчиком 21.09, решение 5: зеркало «Не тот блок» в радаре.
        "wrong_block": "Не тот блок (это технологический сигнал)",
        "other": "Другое",
    }
    return [{"value": value, "label": labels[value]} for value in repository.FEEDBACK_REASONS
            if target == "article" or value not in repository.ARTICLE_ONLY_FEEDBACK_REASONS]


@app.get("/api/feedback")
def get_feedback(article_id: int | None = None, source_id: int | None = None,
                 user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if article_id is None and source_id is None:
        raise HTTPException(status_code=400, detail="Нужен article_id или source_id")
    entry = repository.get_feedback_entry(int(user["id"]), article_id=article_id, source_id=source_id)
    return {"ok": True, "entry": _clean(entry) if entry else None}


@app.post("/api/feedback")
def save_feedback(payload: FeedbackIn, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Оставить ОС по сигналу или по источнику: оценки 1-5, быстрая причина, комментарий.

    Пер-юзерная: это мнение конкретного человека, а не общий факт. Свод по источникам
    (`/api/feedback/sources`) собирает их вместе: там и появляется общая картина.

    Явный `"reason": null` снимает причину: так фронт шлёт повторный клик по чипу. Явно
    присланный пустой комментарий стирает его: так фронт шлёт очищенное поле. Не
    присланное поле, как и раньше, не трогается: частичное сохранение не стирает остальное.
    """
    comment = (payload.comment or "").strip() or None
    try:
        entry = repository.save_feedback_entry(
            int(user["id"]),
            article_id=payload.article_id,
            source_id=payload.source_id,
            reason=payload.reason,
            clear_reason="reason" in payload.model_fields_set and payload.reason is None,
            usefulness=payload.usefulness,
            translation=payload.translation,
            source_quality=payload.source_quality,
            comment=comment,
            clear_comment="comment" in payload.model_fields_set and comment is None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "entry": _clean(entry)}


@app.get("/api/feedback/sources")
def feedback_sources(limit: int = Query(300, ge=1, le=1000),
                     user: dict[str, Any] = Depends(require_admin)) -> list[dict[str, Any]]:
    """Свод оценок по источникам: на что люди жалуются системно."""
    return [_clean(row) for row in repository.feedback_source_summary(limit=limit)]


@app.get("/api/feedback/training-set")
def feedback_training_set(limit: int = Query(500, ge=1, le=2000), reason: str | None = None,
                          user: dict[str, Any] = Depends(require_admin)) -> list[dict[str, Any]]:
    """Накопленная ОС в виде, пригодном для обучения агентов.

    Самодостаточна намеренно: ИИ на проде считается на внешнем воркере БЕЗ доступа к БД,
    поэтому выборка везёт с собой заголовок, суть и имя источника.
    """
    return [_clean(row) for row in repository.feedback_training_set(limit=limit, reason=reason)]


# Расход ИИ видят только администраторы, как «Статистику» (решение владельца). Учётки из регистрации (16.11)
# расширили круг пользователей, поэтому отчёты закрыты так же.
@app.get("/api/reports/ai-cost")
def ai_cost(user: dict[str, Any] = Depends(require_admin)) -> list[dict[str, Any]]:
    return [_clean(row) for row in repository.ai_cost_report()]


@app.get("/api/reports/ai-article-cost")
def ai_article_cost(
    limit: int = Query(20, ge=1, le=200),
    include_partial: bool = False,
    user: dict[str, Any] = Depends(require_admin),
) -> list[dict[str, Any]]:
    return [_clean(row) for row in repository.ai_article_cost_report(limit=limit, complete_only=not include_partial)]


@app.post("/api/signals/topics/seed")
def seed_signal_topics(user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    from oiltech_digest.signal_discovery import seed_default_radar_topics

    return {"ok": True, "topics": seed_default_radar_topics()}


def _company_filter(
    # «Всё про компанию» (#97): участник карточки: та же компания по правилу «одна компания» (word_forms) или её
    # дочернее общество по списку «дочка → мать» (экран «Группы компаний», решение владельца 20.10).
    company: str | None = Query(None, max_length=200),
    # Имена участников и список дочек фильтр читает из базы: только после входа.
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, list[str]] | None:
    """Фильтр «всё про компанию», здесь, на границе: кого он показывает (group: сама компания и её дочки по цепочке,
    signal_card_filters.company_group) и под какими именами участников в базе (names: выборка сверяет их точно).
    Нет компании: нет фильтра; есть: фильтр есть, и компания, которой нет ни в одной карточке, даёт пустой список
    сигналов, а не все. Список дочек читается на каждом запросе: правка на экране «Группы компаний» действует
    сразу, без выката. Список сигналов и сводка берут фильтр зависимостью: в одном запросе он считается один раз."""
    if not (company or "").strip():
        return None
    group = signal_card_filters.company_group(company, company_parents_repo.pairs())
    return {"group": group, "names": signal_card_filters.group_names(group, repository.participant_names())}


SHOWCASE_MONTH_PATTERN = r"^(\d{4}-(0[1-9]|1[0-2])|all)$"


def showcase_month(month: str | None) -> str | None:
    """Месяц витрины для выборки: None значит все месяцы («all»); без параметра текущий месяц по Москве."""
    if month == "all":
        return None
    return month or feed_window.month_key(feed_window.current().today.replace(day=1))


def _radar_screen_filters(
    maturity: str | None = Query(None, pattern="^(watch|shortlist|proven|reject)$"),
    theme: str | None = None,
    # Поиск, период «Поступил» (даты по Москве) и балл: на сервере, по всему радару, а не по
    # загруженной странице (замечание заказчика 19.09).
    q: str | None = Query(None, max_length=200),
    since: date | None = None,
    until: date | None = None,
    min_score: float | None = Query(None, ge=0, le=100),
    max_score: float | None = Query(None, ge=0, le=100),
    # Отсеянные и скрытые (бизнес, смешанные, старые, не про нефтесервис, брак судьи, отсеянное
    # поиском, архив): только админу (решение владельца 05.10: эксперт заказчика тоже админ).
    hidden: bool = False,
    # Витрина (#95, ADR 0003): «technology», технологический радар, как был; «business»:
    # сигналы категории «бизнес» обоих происхождений (лента и находки радара).
    showcase: str = Query("technology", pattern="^(technology|business)$"),
    # Атрибуты карточки сигнала (#97): значение справочника или «не определено». technology_maturity:
    # зрелость технологии; maturity выше: решение радара (наблюдать / кандидат / подтверждено).
    event_type: str | None = Query(None, max_length=100),
    region: str | None = Query(None, max_length=100),
    technology_class: str | None = Query(None, max_length=100),
    technology_maturity: str | None = Query(None, max_length=100),
    # Страна (#137): имя справочника стран; сигнал находится и по стране события, и по стране участника.
    country: str | None = Query(None, max_length=100),
    # «Всё про компанию» (#97): с дочками по списку «дочка → мать» (_company_filter).
    company_filter: dict[str, list[str]] | None = Depends(_company_filter),
    # Раздел отклонённого «кто убрал → причина» (#130), только админу: вместо витрины его публикации любой
    # категории, у каждой короткая причина (section_reason).
    section: str | None = Query(None, max_length=60),
    # Плашка над списком (решение владельца 23.10): «новые за 7 дней», «в дайджесте», «с обратной связью»:
    # список тех же карточек, что посчитала плашка.
    tile: str | None = Query(None, pattern="^(new_7d|in_digest|with_feedback)$"),
    # Наличие ОС (решение владельца 03.11): with значит у карточки есть запись блока «Обратная связь» (её «Оценки
    # людей»), without значит нет; «В дайджест» не ОС.
    feedback: str | None = Query(None, pattern="^(with|without)$"),
    # Способ сбора (db/collection_methods.py): каким путём пришла карточка; несколько значений сразу, любое из них.
    collected_via: list[str] | None = Query(None),
    # Месяц витрины, тот же, что у выпуска: «ГГГГ-ММ» или «all» (все месяцы: поиск по номеру и словам). Без параметра
    # текущий месяц по Москве: что видно в месяце витрины, то и может попасть в выпуск этого месяца.
    month: str | None = Query(None, pattern=SHOWCASE_MONTH_PATTERN),
    # «Не оценено мной»: карточки без записи блока ОС того, кто смотрит (номер учётки подставляет точка).
    unrated: bool = False,
) -> dict[str, Any]:
    if hidden and showcase != "technology":
        raise HTTPException(status_code=422, detail="«Отсеянные и скрытые» есть только у технологического радара")
    found_section = rejected_sections.find(section) if section else None
    if section and found_section is None:
        raise HTTPException(status_code=422, detail=f"Неизвестный раздел отклонённого: {section}")
    try:
        card = {column: signal_card_filters.checked_choice(column, value) for column, value in (
            ("event_type", event_type), ("region", region), ("technology_class", technology_class),
            ("technology_maturity", technology_maturity),
        )}
        card["country"] = signal_card_filters.checked_country(country)
        card["collected_via"] = collection_methods.checked(collected_via)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "showcase": showcase,
        "hidden": hidden,
        "maturity": maturity,
        "theme": theme,
        "q": (q or "").strip() or None,
        "since": since,
        "until": until,
        "min_score": min_score,
        "max_score": max_score,
        **card,
        # Пустой список имён: фильтр, который ничего не нашёл, а не «без фильтра».
        "company_names": None if company_filter is None else company_filter["names"],
        "section": found_section,
        "tile": tile,
        "feedback": feedback,
        "month": showcase_month(month),
        "unrated": unrated,
    }


def _with_viewer(filters: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    """«Не оценено мной» считается по учётке того, кто смотрит."""
    found = dict(filters)
    found["unrated_by"] = int(user["id"]) if found.pop("unrated", False) else None
    return found


@app.get("/api/signals")
def list_signals(
    filters: dict[str, Any] = Depends(_radar_screen_filters),
    sort: str = Query("score_desc", pattern="^(score_desc|date_desc|score_asc)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    evidence_limit: int = Query(3, ge=0, le=20),
    user: dict[str, Any] = Depends(require_user),
) -> list[dict[str, Any]]:
    _guard_hidden_radar(filters, user)
    cards = repository.list_signals(**_with_viewer(filters, user), sort=sort, limit=limit, offset=offset)
    # Значок «ждёт решения» (ОС v2): ждущая правка участника по карточке, только администратору (решает её только он);
    # включает и выключает его настройка контура ОС. Без ждущих правок на странице настройку не читаем.
    badge = False
    if (user.get("role") or "user") == "admin" and any(row.get("feedback_pending") for row in cards):
        badge = bool(feedback_settings.current()["card_badge"])
    # Ссылки всей страницы: одним запросом (не подключением к базе на карточку).
    evidence = repository.list_radar_evidence([int(row["id"]) for row in cards], limit=evidence_limit)
    # Отклики потребителя выпуска (#200): счёт по корню склейки, строка на карточке только администратору.
    reactions = (exchange_reactions.card_counts([int(row["id"]) for row in cards])
                 if (user.get("role") or "user") == "admin" else {})
    # Месяц выпуска карточки закрыт: «В дайджест» и «Убрать» на экране неактивны. Правило то
    # же, что у отказа в PATCH /api/signals/{id}: экран своей формулы не держит.
    window = feed_window.current()
    admin = (user.get("role") or "user") == "admin"
    rows = []
    for row in cards:
        # Почта автора отметки рядом с именем только администратору: имя пишет сам человек, а почту подделать нельзя.
        if not admin:
            row = {**row, "feedback_blocks": [{key: value for key, value in block.items() if key != "author_email"}
                                              for block in row.get("feedback_blocks") or []]}
        # Словесная оценка: по порогам ленты (80/65/40), как у бизнес-сигналов (документ
        # заказчика 19.09); цвет балла на экране: по этому слову, как в ленте. У сигнала с баллами второго
        # вызова «Карточки» (#132) его ступень: сильный, полезный, наблюдать, слабый. Балла нет, нет и подписи
        # (signal_scoring.unscored). Та же подпись у статьи в /api/articles: «Дайджест» и витрины показывают один балл.
        unscored = signal_scoring.unscored(row)
        score = None if unscored else float(row.get("score") or 0)
        label = signal_scoring.label(score, row.get("score_band"))
        rows.append(_clean({
            **row,
            "score_label": label,
            # Ступень словом словаря (сильный, полезный, наблюдать, слабый) и у прежнего балла: строка карточки.
            "score_step": signal_scoring.step_word(score, row.get("score_band")),
            # «Не тот блок» (#132): до ответа второго вызова баллы «пересчитываются».
            "scores_pending": row.get("scores_stale_since") is not None,
            "unscored": unscored,
            "digest_locked": not window.is_open(row["digest_month"]),
            "evidence": evidence.get(int(row["id"]), []),
            "feedback_pending": row.get("feedback_pending") if badge else None,
            **({"consumer_reactions": reactions[int(row["id"])]} if int(row["id"]) in reactions else {}),
        }))
    return rows


@app.get("/api/signals/weekly")
def signal_radar_weekly(
    days: int = Query(7, ge=1, le=31),
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    """«Итоги недели» радара: что вышло, что отсеяно и почему, что ждёт разбора, сколько отзывов."""
    weekly = repository.radar_weekly_summary(days=days)
    if user.get("role") != "admin":
        # Отсеянное и скрытое, служебное, как и сам раздел: число и причины только админу.
        weekly.pop("filtered", None)
        weekly.pop("filtered_reasons", None)
    return _clean(weekly)


@app.get("/api/signals/summary")
def signal_radar_summary(
    filters: dict[str, Any] = Depends(_radar_screen_filters),
    company_filter: dict[str, list[str]] | None = Depends(_company_filter),
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    """Числа над списком радара: всего карточек, сколько в выборке и тематики для фильтра. С фильтром «всё про
    компанию», и кого он показывает (company_group: сама компания первой, затем её дочки по списку): экран пишет
    это рядом с полем «Компания»."""
    _guard_hidden_radar(filters, user)
    # Число отсеянных и скрытых: служебное, как и сами карточки; участнику его не считают и не отдают.
    summary = repository.signal_radar_summary(**_with_viewer(filters, user), with_rejected=user.get("role") == "admin",
                                              unrated_for=int(user["id"]))
    if company_filter is not None:
        summary["company_group"] = company_filter["group"]
    return _clean(summary)


@app.get("/api/signals/dictionaries")
def signal_card_dictionaries(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Значения фильтров атрибутов карточки на экранах: справочники агента «Карточка сигнала»; что можно вписать,
    возвращая отклонённое: по справочнику «Отбора»; и способы сбора карточки с подписями."""
    from oiltech_digest.otbor_answer import return_choices
    from oiltech_digest.otbor_pack_format import load_dictionaries

    from oiltech_digest import signal_themes

    return {**signal_card_filters.screen_dictionaries(), "otbor_return": return_choices(load_dictionaries()),
            "collected_via": collection_methods.choices(),
            # Темы радара: значения поля формы ОС «Атрибуты сигнала» (ОС v2).
            "themes": signal_themes.names(repository.list_enabled_tags())}


def _guard_hidden_radar(filters: dict[str, Any], user: dict[str, Any]) -> None:
    section = filters.get("section")
    if user.get("role") == "admin" or not (filters.get("hidden") or section is not None):
        return
    # Раздел «Убрано людьми» участнику открывает настройка контура ОС (#189); остальные разделы только администратору.
    if (not filters.get("hidden") and section.key == "people"
            and feedback_settings.current()["removed_visible_to"] == "all"):
        return
    raise HTTPException(status_code=403, detail="Отсеянные и скрытые карточки радара доступны только администратору")


def _guard_signal_digest_month(signal_id: int, target_status: str | None) -> None:
    """«В дайджест» и «Убрать» у карточки радара закрытого месяца: отказ (решение владельца
    29.09), как статус статьи из архива ленты: выпуск прошлого месяца: только просмотр.

    Месяц карточки: месяц её поступления на радар по Москве (feed_window.signal_month_sql):
    по нему сборщик кладёт её в выпуск. Открытые месяцы, окно ленты: текущий, а до
    FEED_ROLLOVER_DAY ещё и прошлый, пока собирается его выпуск. Отказ: только если запрос
    ставит или снимает «в дайджест»: другой статус у выбранной карточки тоже вывел бы её из
    выпуска закрытого месяца. Статус мимо выпуска, комментарий и отзыв окно не трогает.
    """
    if target_status is None:
        return
    state = marks.signal_digest_state(signal_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Signal not found")
    month, current_status = state
    if "digest" not in (target_status, current_status) or feed_window.current().is_open(month):
        return
    closed = feed_window.month_label(feed_window.parse_month(month))
    raise HTTPException(
        status_code=409,
        detail=(
            f"Карточка радара относится к архиву за {closed} (по дате поступления на радар). "
            "Архив открыт только для просмотра: отметку «в дайджест» у карточек прошлых месяцев "
            "ставить и снимать нельзя."
        ),
    )


_SIGNAL_STATUSES = frozenset({"watch", "digest", "archive", "noise", "duplicate"})


@app.patch("/api/signals/{signal_id}")
def update_signal(signal_id: int, patch: SignalPatch, user: dict[str, Any] = Depends(require_user),
                  x_oiltech_place: str | None = Header(default=None)) -> dict[str, Any]:
    if patch.status is not None and patch.status not in _SIGNAL_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown signal status")
    if patch.status == "digest" or patch.selected_for_digest:
        refusal = repository.signal_digest_refusal(signal_id)
        if refusal:
            raise HTTPException(status_code=409, detail=f"В дайджест не ставится: {refusal}")
    article_id = repository.feed_signal_article(signal_id)
    if article_id is not None:
        # Одна механика на две витрины (решение владельца 23.10): у сигнала ленты отметка: его статьи, та же,
        # что ставит лента статей; там же правило закрытого месяца и журнал. «Наблюдать» у статьи: «новая».
        # Прочие статусы и комментарий статьи: в ленте статей, витрина их не меняет.
        if patch.status not in (None, "digest", "watch") or patch.analyst_comment is not None:
            raise HTTPException(status_code=422,
                                detail="У сигнала ленты витрина меняет только отметку «в дайджест»")
        status = "new" if patch.status == "watch" else patch.status
        return _update_article(article_id, ArticlePatch(status=status, selected_for_digest=patch.selected_for_digest,
                                                        analyst_comment=patch.analyst_comment), user,
                               place=interest.place_of(user, x_oiltech_place), signal_id=signal_id)
    target_status = patch.status
    if target_status is None and patch.selected_for_digest is not None:
        target_status = "digest" if patch.selected_for_digest else "watch"
    _guard_signal_digest_month(signal_id, target_status)
    try:
        marks.set_signal_mark(
            signal_id,
            status=target_status,
            analyst_comment=patch.analyst_comment,
            user_id=int(user["id"]),
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Signal not found")
    if target_status == "digest":
        repository.record_signal_feedback_event(
            None,
            "added_to_digest",
            signal_id=signal_id,
            user_id=int(user["id"]),
            comment=patch.analyst_comment,
        )
        interest.record(int(user["id"]), "digest_mark", interest.place_of(user, x_oiltech_place),
                        signal_id=signal_id)
    return {"ok": True}


@app.post("/api/signals/{signal_id}/return")
def return_rejected_signal(signal_id: int, payload: SignalReturnIn,
                           user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Вернуть карточку из «Отклонённых» (#132, спека #128; с #189 из любого раздела: решение владельца 13.11): человек
    вписывает то, что ставит «Отбор», отрасль, связь и применение, категорию, и публикация идёт по остатку конвейера с
    пометкой «спорное». Решение человека повтор «Отбора» не перезаписывает. Только админ: разделы отклонённого видит
    только он (решение 05.10). Возврат ложится в журнал ОС строкой «сразу» и отменяется оттуда (#189)."""
    from oiltech_digest.db import human_return
    from oiltech_digest.otbor_answer import return_problems
    from oiltech_digest.otbor_pack_format import load_dictionaries

    values = {"industry": payload.industry.strip(), "oilfield_relevance": payload.oilfield_relevance.strip(),
              "oilfield_application": " ".join(payload.oilfield_application.split())[:400],
              "category": payload.signal_category.strip()}
    problems = return_problems(values, load_dictionaries())
    if problems:
        raise HTTPException(status_code=422, detail="Вернуть нельзя: " + "; ".join(problems))
    done = human_return.human_return(signal_id, values, author=user.get("email"), user_id=int(user["id"]))
    if done is None:
        raise HTTPException(status_code=404, detail="Signal not found")
    if done == human_return.REMOVED_BY_PEOPLE:
        raise HTTPException(status_code=409, detail="Карточку убрали люди: её возвращает «Вернуть» прежним решением")
    if done == human_return.NOT_REJECTED:
        raise HTTPException(status_code=409, detail="Вернуть можно только карточку из «Отклонённых»")
    if done == human_return.NOT_SHOWABLE:
        raise HTTPException(status_code=409, detail="Вернуть некуда: с такой категорией карточку не видно ни в одной "
                                                    "витрине (категория «другое» или статья ленты вне открытого "
                                                    "месяца); ничего не изменено")
    return {"ok": True}


@app.post("/api/signals/{signal_id}/restore")
def restore_removed_signal(signal_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«Вернуть» в разделе «Убрано людьми» (#188, спека #187): прежнее решение «Отбора», каким оно было до «Не
    релевантно» администратора, и карточка снова там, где была. Только админ: разделы отклонённого видит только он."""
    from oiltech_digest.db import removed_by_people

    done = removed_by_people.restore(signal_id, author=user.get("email"))
    if done is None:
        raise HTTPException(status_code=404, detail="Signal not found")
    if done == removed_by_people.NOT_REMOVED:
        raise HTTPException(status_code=409, detail="Так возвращается только убранное людьми")
    # Уборка, которую вернули мимо журнала ОС, в журнале отменена (#189).
    feedback_journal.after_restore(signal_id, author=user.get("email"), user_id=int(user["id"]))
    return {"ok": True}


# Отметку ОС оставляет любой допущенный пользователь, одной формой у любой карточки обеих витрин и в «Отклонённых»
# (#188, спека #187), и пишется она одним путём. Явные действия (правка заголовка и сути, «Не тот блок», «Дубль», «Не
# релевантно») сразу применяет только отметка администратора; отметка остальных только записывается и видна блоком.
@app.post("/api/signals/feedback")
def create_signal_feedback(payload: SignalFeedbackCreate, user: dict[str, Any] = Depends(require_user),
                           x_oiltech_place: str | None = Header(default=None)) -> dict[str, Any]:
    from oiltech_digest.signal_feedback import record_feedback

    applies = (user.get("role") or "user") == "admin"
    try:
        result = record_feedback(payload.model_dump(), user_id=int(user["id"]), author=user.get("email"),
                                 applies=applies)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    interest.record(int(user["id"]), "feedback_saved", interest.place_of(user, x_oiltech_place),
                    signal_id=payload.signal_id)
    return {"ok": True, **result, "block": _feedback_block(result["event_id"], payload, user, applied=applies,
                                                           edit=result.get("participant_edit"))}


def _guard_material_month(signal_id: int) -> None:
    """Правка материала выпуска закрытого месяца получает отказ (#162): выпуск прошлого месяца только на просмотр (решение
    владельца 30.09), как отметка «в дайджест» (_guard_signal_digest_month). Месяц тот же, что у выпуска
    (repository.signal_issue_month_sql); у сигнала ленты без статьи месяца нет, и править его нечего."""
    try:
        month = repository.signal_issue_month(signal_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Signal not found")
    if month and feed_window.current().is_open(month):
        return
    where = f"к архиву за {feed_window.month_label(feed_window.parse_month(month))}" if month else "к архиву"
    raise HTTPException(status_code=409, detail=(
        f"Материал относится {where}. Архив открыт только для просмотра: "
        "заголовок, суть, подпись, гипотезу и картинку материала прошлых месяцев менять нельзя."
    ))


@app.patch("/api/signals/{signal_id}/issue-material")
def edit_issue_material(signal_id: int, patch: IssueMaterialPatch,
                        user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Правка материала выпуска с экрана «Дайджест» и с карточки сигнала (#162, ADR 0006): поля живут на сигнале
    материала, у статьи ленты на её сигнале ленты, поэтому витрина и выпуск показывают один текст. Правит только
    администратор (решение владельца 12.11, #188): участник предлагает правку текста отметкой ОС на карточке, она
    только записывается. Заголовок и суть ложатся в журнал ОС с автором, применённой записью, как правка
    администратора в отметке ОС: это правка текста выпуска. Выпуск закрытого месяца только на
    просмотр (решение владельца 30.09): правка его материала получает отказ, поэтому закрытый выпуск хранит поля,
    какими они были до закрытия. Месяц тот же, что у выпуска (repository.signal_issue_month_sql). Раздел «Гипотеза
    для Компании» выключен (config.ISSUE_HYPOTHESIS_ENABLED, решение владельца 22.11): правка гипотезы получает
    отказ."""
    if patch.hypothesis is not None:
        _require_hypothesis_section()
    if patch.picture is not None and patch.picture not in issue_edits_store.PICTURES:
        raise HTTPException(status_code=422, detail="Картинка материала: своя (own) или заглушка темы (placeholder)")
    _guard_material_month(signal_id)
    title = " ".join((patch.title or "").split())
    summary = (patch.summary or "").strip()
    if (title or summary) and not repository.signal_selected_for_digest(signal_id):
        # Правка текста мимо отметки ОС есть только у материала выпуска (#162): у прочих карточек заголовок и суть
        # правит отметка ОС администратора (#188, api.create_signal_feedback).
        raise HTTPException(status_code=409, detail="Заголовок и суть правятся у материала выпуска: "
                                                    "сначала отметьте его «в дайджест»")
    if title or summary:
        event_id = repository.record_signal_feedback_event(
            None, "comment_added", signal_id=signal_id, user_id=int(user["id"]),
            corrected_title=title or None, corrected_thesis=summary or None,
        )
        # Правка видна в журнале ОС и отменяется из него, как правка в отметке ОС администратора (#189).
        feedback_journal.record_immediate(
            event_id, signal_id, [feedback_changes.correction_change(event_id, title=bool(title), summary=bool(summary))],
            author=user.get("email"), user_id=int(user["id"]))
    issue_edits_store.set_material(
        signal_id,
        label=" ".join(patch.label.split()) if patch.label is not None else None,
        hypothesis=" ".join(patch.hypothesis.split()) if patch.hypothesis is not None else None,
        picture=patch.picture, author=user.get("email"),
    )
    # Кто правил: экран показывает автора гипотезы сразу, не перечитывая витрину.
    return {"ok": True, "author": user.get("email")}


def _feedback_block(event_id: Any, payload: SignalFeedbackCreate, user: dict[str, Any], *,
                    applied: bool, edit: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Сохранённый блок ОС (#130), как его показывает список на карточке (repository._FEEDBACK_BLOCKS_SQL): экран
    добавляет его, не перечитывая витрину. Оценка: тем же словарём, каким её сохранила запись. Отметка участника без
    прав администратора (#188) блок и с одной правкой заголовка или сути либо «Дублем»: на карточку они не легли, видно
    их только в блоке. Применённая правка без оценки, причины и комментария не блок: она уже на карточке, а список и
    счётчик «Обратная связь: N» её не берут (решение владельца 03.11), поэтому None. edit: правка участника по этой
    отметке (ОС v2): её статус под отметкой."""
    from oiltech_digest.signal_feedback import _normalize_verdict

    verdict = _normalize_verdict(payload.verdict)
    reason = (payload.reason or "").strip() or None
    comment = payload.comment.strip() or None
    title = None if applied else " ".join((payload.corrected_title or "").split()) or None
    thesis = None if applied else (payload.corrected_thesis or "").strip() or None
    duplicate_of = None if applied else payload.duplicate_of_signal_id
    attributes = None if applied else _block_attributes(payload.attributes)
    if not (verdict or reason or comment or title or thesis or duplicate_of or attributes):
        return None
    block = {"id": event_id, "author": profile_store.author_name(user), "verdict": verdict, "reason": reason,
             "comment": comment,
             "proposed_title": title, "proposed_thesis": thesis, "duplicate_of_signal_id": duplicate_of,
             "proposed_attributes": attributes, "applied": applied, "edit_status": (edit or {}).get("status"),
             "in_rules": [], "created_at": datetime.now(timezone.utc).isoformat()}
    # Администратору список на карточке показывает рядом с именем почту автора (имя человек задаёт сам), участнику нет:
    # блок ответа такой же, как в списке у того, кто его сохранил.
    if (user.get("role") or "user") == "admin":
        block["author_email"] = user.get("email")
    return block


def _block_attributes(raw: dict[str, str] | None) -> dict[str, str] | None:
    """«Атрибуты сигнала» отметки участника, как их хранит запись (пустые не пишутся): в её блоке на карточке."""
    from oiltech_digest import feedback_attributes

    try:
        return feedback_attributes.form_values(raw) or None
    except ValueError:
        return None


@app.get("/api/signals/memory")
def signal_memory(
    memory_type: str | None = Query(None),
    status: str | None = Query("active"),
    limit: int = Query(100, ge=1, le=500),
    user: dict[str, Any] = Depends(require_admin),
) -> list[dict[str, Any]]:
    from oiltech_digest.signal_feedback import FEEDBACK_MEMORY_TYPES

    if memory_type and memory_type not in FEEDBACK_MEMORY_TYPES:
        raise HTTPException(status_code=400, detail="Unknown signal memory type")
    normalized_status = status.strip() if isinstance(status, str) and status.strip() else None
    return [_clean(row) for row in repository.list_signal_agent_memory(memory_type=memory_type, status=normalized_status, limit=limit)]


@app.get("/api/signals/search-health")
def signal_search_health(user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Здоровье поиска последнего ежедневного прогона радара, только админу: в скольких темах поиск GPT не ответил
    и первая ошибка.

    23-27.09 поиск (тогда Brave) не отвечал во всех темах, задача оставалась ok, и пять дней этого никто
    не видел. Обычный пользователь сюда не ходит (403), его экран не меняется."""
    run = repository.latest_signal_generation_run(
        payload_subset={"schedule": background_jobs.DAILY_SIGNAL_DISCOVERY_MARKER}
    )
    result = (run or {}).get("result_json") or {}
    health = result.get("search_health")
    if not run or not health:
        return {"search_health": None}
    return _clean({"search_health": {
        **health,
        "run_id": run["id"],
        "job_id": run["background_job_id"],
        "run_at": run["run_at"],
        "status": run["status"],
        "signals": result.get("signals"),
    }})


@app.post("/api/jobs/signal-discovery")
def enqueue_signal_discovery(payload: SignalDiscoveryRequest, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    if payload.days < 1 or payload.days > 90:
        raise HTTPException(status_code=400, detail="days must be between 1 and 90")
    from oiltech_digest import signal_discovery

    try:
        # Модель поиска GPT и прочие его настройки (#138): решение ядра, едут в задаче.
        research = signal_discovery.research_settings(offline=payload.offline, days=payload.days)
    except signal_discovery.SearchSetupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Поиск GPT зовёт любой прогон радара, а прямой вызов OpenAI с РФ-адреса получает 403
    # unsupported_country_region_territory. Маршрут прогона не офлайн берём у политики; офлайн идёт в default на ядре
    # РФ, и поиск там получает 403 (проверка радара только с --no-offline).
    decision = network_policy.route_ai_processing()
    job = background_jobs.enqueue(
        "signal_discovery",
        {**payload.model_dump(), **research},
        user_id=int(user["id"]),
        queue_name=decision.queue_name if not payload.offline else "default",
        execution_region=decision.execution_region if not payload.offline else "ru",
        capability=decision.capability if not payload.offline else None,
        # Одна попытка, как у ежедневной и CLI: прогон оплачивается целиком.
        max_attempts=1,
    )
    return {"ok": True, "job": _job_payload(job)}


@app.get("/api/digest-content")
def digest_content(month: str = "", limit: int = Query(100, ge=1, le=500),
                   min_score: float = 0,
                   max_score: float | None = None,
                   search: str = "",
                   top_tag: str = "",
                   user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return _clean(
        build_digest_content(
            month=month,
            limit=limit,
            min_score=min_score,
            max_score=max_score,
            search=search.strip() or None,
            top_tag=top_tag.strip() or None,
        )
    )


@app.get("/api/digest-preview.pdf")
def digest_preview_pdf(month: str = "", limit: int = Query(100, ge=1, le=500),
                       min_score: float = 0,
                       max_score: float | None = None,
                       search: str = "",
                       top_tag: str = "",
                       fresh: bool = False,
                       user: dict[str, Any] = Depends(require_user)) -> Response:
    """Предпросмотр выпуска сразу в PDF (решение владельца 23.10): тот же выпуск и та же вёрстка, что у выгрузки
    PDF, но для окна экрана: inline, без файла в exports и без строки export_jobs. Сборки по одной, тот же выпуск
    отдаётся без повторной сборки (render_digest_preview_pdf); «Обновить PDF» (`fresh`) собирает заново."""
    content = build_digest_content(
        month=month,
        limit=limit,
        min_score=min_score,
        max_score=max_score,
        search=search.strip() or None,
        top_tag=top_tag.strip() or None,
    )
    try:
        pdf = render_digest_preview_pdf(content, fresh=fresh)
    except RuntimeError as exc:  # нет Chromium, занят сборкой, браузер упал: понятное сообщение, не 500
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="digest-preview.pdf"', "Cache-Control": "no-store"},
    )


@app.get("/api/digest-branding")
def digest_branding(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return _clean(get_digest_branding())


@app.put("/api/digest-branding")
def update_digest_branding(payload: DigestBrandingIn, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return {"ok": True, "branding": _clean(save_digest_branding(payload.model_dump()))}


def _guard_issue_edit(month: str, article_ids: list[int]) -> None:
    """Правка черновика выпуска: месяц «ГГГГ-ММ», не архивный, и без статей из архива.

    Решение владельца 23.09: прошлый выпуск: только просмотр и выгрузка. Статью прошлого
    месяца нельзя провести и в выпуск открытого месяца: PUT принимает готовый список
    статей, и без этой проверки «из архива в дайджест» проходило бы запросом в обход ленты.
    """
    try:
        issue_month = feed_window.parse_month(month)
    except ValueError:
        raise HTTPException(status_code=422, detail="Месяц выпуска задаётся как ГГГГ-ММ")
    window = feed_window.current()
    if not window.is_open(feed_window.month_key(issue_month)):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Выпуск за {feed_window.month_label(issue_month)} в архиве: "
                "его можно смотреть и выгружать, но не менять."
            ),
        )
    periods = repository.article_period_months(article_ids)
    closed = sorted(m for m in periods if not window.is_open(m))
    if closed:
        labels = ", ".join(feed_window.month_label(feed_window.parse_month(m)) for m in closed)
        raise HTTPException(
            status_code=409,
            detail=f"В выпуск нельзя добавить статьи из архива ({labels}): архив открыт только для просмотра.",
        )
    # У каждого месяца свой выпуск (29.09). 1-4 числа открыты два месяца, и «Все месяцы» +
    # «Сохранить draft» клали в черновик следующего месяца статьи предыдущего: тот их терял.
    foreign = sorted(m for m in periods if m != feed_window.month_key(issue_month))
    if foreign:
        labels = ", ".join(feed_window.month_label(feed_window.parse_month(m)) for m in foreign)
        raise HTTPException(
            status_code=409,
            detail=(
                f"В выпуск за {feed_window.month_label(issue_month)} нельзя добавить статьи другого "
                f"месяца ({labels}). У каждого месяца свой выпуск, выберите месяц выпуска."
            ),
        )


class IssueHighlightIn(BaseModel):
    section: str  # ключ раздела выпуска (digest_materials.SECTIONS)
    text: str = Field(default="", max_length=600)


@app.put("/api/issue-highlights/{month}")
def save_issue_highlight(month: str, payload: IssueHighlightIn,
                         user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """«Главное в выпуске» (#162): строка раздела месяца на обложке PDF, пишет человек на экране «Дайджест»; пустая
    возвращает перечень рубрик раздела. Выпуск закрытого месяца только на просмотр, как его черновик."""
    if payload.section not in {section.key for section in digest_materials.SECTIONS}:
        raise HTTPException(status_code=422, detail="Раздел выпуска: business или technology")
    _guard_issue_edit(month, [])
    issue_edits_store.save_highlight(month, payload.section, " ".join(payload.text.split()), user_id=int(user["id"]))
    return {"ok": True}


@app.post("/api/monthly-digests")
def create_monthly_digest(payload: DigestRequest, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    # Состав собирается на сервере из выбранного за этот месяц, поэтому архивных статей в
    # нём не будет, если сам месяц открыт.
    _guard_issue_edit(payload.month, [])
    return _clean(
        save_digest_draft(
            month=payload.month,
            limit=payload.limit,
            min_score=payload.min_score,
            max_score=payload.max_score,
            search=payload.search.strip() or None,
            top_tag=payload.top_tag.strip() or None,
        )
    )


@app.get("/api/monthly-digests/{month}")
def get_monthly_digest(month: str, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    digest = repository.get_monthly_digest(month)
    if digest is None:
        raise HTTPException(status_code=404, detail="Digest not found")
    return _clean(digest)


@app.put("/api/monthly-digests/{month}")
def update_monthly_digest(month: str, payload: MonthlyDigestUpdateRequest, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    _guard_issue_edit(month, [item.article_id for item in payload.items])
    saved = repository.save_monthly_digest(
        month=month,
        title=payload.title or f"Нефтесервисный дайджест · {month}",
        items=[item.model_dump() for item in payload.items],
        status=payload.status,
    )
    return _clean(saved)


@app.get("/api/digest-email", response_class=HTMLResponse)
def digest_email(month: str = "", limit: int = Query(100, ge=1, le=500),
                 min_score: float = 0,
                 max_score: float | None = None,
                 search: str = "",
                 top_tag: str = "",
                 user: dict[str, Any] = Depends(require_user)) -> HTMLResponse:
    content = build_digest_content(
        month=month,
        limit=limit,
        min_score=min_score,
        max_score=max_score,
        search=search.strip() or None,
        top_tag=top_tag.strip() or None,
    )
    return HTMLResponse(render_digest_email(content))


@app.get("/api/jobs")
def list_jobs(
    status: str | None = Query(None, pattern="^(queued|running|finalizing|ok|failed)$"),
    kind: str | None = None,
    queue_name: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    user: dict[str, Any] = Depends(require_user),
) -> list[dict[str, Any]]:
    user_id = None if (user.get("role") or "user") == "admin" else int(user["id"])
    return [
        _job_payload(row)
        for row in repository.list_background_jobs(
            status=status,
            kind=kind,
            queue_name=queue_name,
            user_id=user_id,
            limit=limit,
        )
    ]


@app.get("/api/jobs/{job_id}")
def get_job(job_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    job = _get_scoped_background_job(job_id, user)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return _job_payload(job)


@app.get("/api/jobs/{job_id}/download")
def download_job_result(job_id: int, user: dict[str, Any] = Depends(require_user)) -> FileResponse:
    job = _get_scoped_background_job(job_id, user)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job["status"] != "ok":
        raise HTTPException(status_code=409, detail="Job is not finished")
    path = background_jobs.job_download_path(job)
    if path is None or not path.exists():
        raise HTTPException(status_code=404, detail="Job result file not found")
    result = job.get("result_json") or {}
    return FileResponse(
        str(path),
        media_type=result.get("media_type") or "application/octet-stream",
        filename=result.get("filename") or path.name,
    )


@app.post("/api/jobs/digest-export")
def enqueue_digest_export(payload: DigestExportJobRequest, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if payload.export_format not in {"pdf", "doc", "docx", "html", "json"}:
        raise HTTPException(status_code=400, detail="Unsupported export format")
    if payload.limit < 1 or payload.limit > 500:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 500")
    decision = network_policy.route_digest_export(payload.export_format)
    job = background_jobs.enqueue(
        "digest_export",
        payload.model_dump(),  # выпуск общий (#111): учётка: только владелец задачи
        user_id=int(user["id"]),
        queue_name=decision.queue_name,
        execution_region=decision.execution_region,
        capability=decision.capability,
    )
    return {"ok": True, "job": _job_payload(job)}


@app.post("/api/jobs/process")
def enqueue_process_articles(payload: ProcessRequest, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    if payload.limit < 1 or payload.limit > 500:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 500")
    decision = network_policy.route_ai_processing()
    job = background_jobs.enqueue(
        "process_articles",
        payload.model_dump(),
        user_id=int(user["id"]),
        queue_name=decision.queue_name,
        execution_region=decision.execution_region,
        capability=decision.capability,
    )
    return {"ok": True, "job": _job_payload(job)}


def require_external_worker(authorization: str | None = Header(default=None)) -> None:
    # Тот же отказ ворота тела (request_guard) дают раньше, до чтения тела; здесь он для маршрута.
    refusal = external_worker_refusal(authorization)
    if refusal is not None:
        raise HTTPException(status_code=refusal[0], detail=refusal[1])


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _lease_seconds(value: int | None) -> int:
    requested = value or config.EXTERNAL_WORKER_DEFAULT_LEASE_SECONDS
    return min(max(int(requested), 30), 3600)


@app.post("/api/external-worker/claim")
def external_worker_claim(
    payload: ExternalWorkerClaimRequest,
    x_worker_build: str | None = Header(default=None),
    x_worker_contract: str | None = Header(default=None),
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    try:
        repository.record_external_consumer(
            payload.worker_id, queues=payload.queues, build=(x_worker_build or "").strip()[:64] or None,
            contract_number=contract.parse_contract(x_worker_contract),
        )
    except Exception:  # noqa: BLE001 - учёт версий не должен останавливать выдачу задач
        logger.warning("external_consumer_record_failed worker=%s", payload.worker_id, exc_info=True)
    repository.requeue_expired_external_leases()
    lease_token = secrets.token_urlsafe(32)
    job = repository.claim_external_background_job(
        queue_names=payload.queues,
        capabilities=payload.capabilities,
        worker_id=payload.worker_id,
        lease_token_hash=_sha256_hex(lease_token),
        lease_seconds=_lease_seconds(payload.max_lease_seconds),
    )
    if job is None:
        return {"job": None}
    try:
        worker_payload = _external_worker_payload(job)
    except repository.ArticlesBusy:
        # Статьи явного списка держит соседняя задача: выдадим позже, когда она закончит,
        # а не параллельно (иначе итог зависел бы от того, чей apply придёт последним).
        repository.defer_claimed_background_job(int(job["id"]), seconds=120)
        return {"job": None}
    except external_ai.InvalidJobPayload as exc:
        # Не выдаём: воркер оплатил бы ответ модели, а запись отказала бы (ревью 27.09).
        repository.fail_background_job(int(job["id"]), f"payload: {exc}")
        return {"job": None}
    needed = contract.required_contract(job.get("kind"), worker_payload)
    given = contract.parse_contract(x_worker_contract) or 0
    if given < needed:
        # Сборка постарше исполнила бы новую форму задачи по-старому, молча (#131): отказ с причиной, видно сразу.
        repository.fail_background_job(
            int(job["id"]), f"сборке NL с контрактом {given} задача не по силам: {contract.REFUSAL} {needed}, "
                            "пересоберите NL (deploy-nl.sh)")
        return {"job": None}
    return {"job": {**_job_payload(job), "payload": worker_payload, "lease_token": lease_token}}


@app.get("/api/external-worker/consumers")
def external_worker_consumers(_: None = Depends(require_external_worker)) -> dict[str, Any]:
    """Сборки и контракты контейнеров NL: для скрипта выката на NL, где базы нет."""
    return _clean(repository.external_consumers_status())


@app.post("/api/external-worker/jobs/{job_id}/page")
def external_worker_page(
    job_id: int,
    payload: ExternalWorkerPageRequest,
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    """Сбор на РФ (добор находок радара, поручение владельца 04.11): страницу, которую воркер NL не открыл, качает
    ядро со своего адреса: в аренде задачи и только для прогона радара; что ядро качает, а что нет, core_page."""
    lease = _sha256_hex(payload.lease_token)
    if not repository.external_background_job_lease_is_active(job_id, lease_token_hash=lease):
        raise HTTPException(status_code=409, detail="Job lease is not active")
    if (repository.get_background_job(job_id) or {}).get("kind") != "signal_discovery":
        raise HTTPException(status_code=403, detail="Сбор страниц только для прогона радара")
    page = core_page.download(payload.url)
    content = page.pop("content", None) or b""
    logger.info("external_worker_page job_id=%s url=%s ok=%s status=%s bytes=%s error=%s", job_id, payload.url[:200],
                page["ok"], page.get("status"), len(content), page.get("error"))
    return {"ok": page["ok"], "status": page.get("status"), "error": page.get("error"),
            "content_b64": base64.b64encode(content).decode("ascii") if content else ""}


@app.post("/api/external-worker/jobs/{job_id}/progress")
def external_worker_progress(
    job_id: int,
    payload: ExternalWorkerProgressRequest,
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    if payload.progress < 0 or payload.progress > 100:
        raise HTTPException(status_code=400, detail="progress must be between 0 and 100")
    ok = repository.update_external_background_job_progress(
        job_id,
        lease_token_hash=_sha256_hex(payload.lease_token),
        progress=payload.progress,
        lease_seconds=_lease_seconds(payload.lease_seconds) if payload.lease_seconds is not None else None,
    )
    if not ok:
        raise HTTPException(status_code=409, detail="Job lease is not active")
    return {"ok": True}


@app.post("/api/external-worker/jobs/{job_id}/heartbeat")
def external_worker_heartbeat(
    job_id: int,
    payload: ExternalWorkerHeartbeatRequest,
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    ok = repository.heartbeat_external_background_job(
        job_id,
        lease_token_hash=_sha256_hex(payload.lease_token),
        lease_seconds=_lease_seconds(payload.lease_seconds),
    )
    if not ok:
        raise HTTPException(status_code=409, detail="Job lease is not active")
    return {"ok": True}


@app.post("/api/external-worker/jobs/{job_id}/complete")
def external_worker_complete(
    job_id: int,
    payload: ExternalWorkerCompleteRequest,
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    result = payload.result
    job = repository.get_background_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    lease_token_hash = _sha256_hex(payload.lease_token)
    # Баг T2 (двойной AI-расход): застолбить завершение АТОМАРНО до применения результата.
    # Пока идёт apply (запись карточек/скоринга + биллинг ai_processing_runs), задача в статусе
    # 'finalizing', и requeue_expired_external_leases (только status='running') её НЕ переотдаст:
    # значит другой воркер не прогонит AI повторно. Лиз истёк/переотдан → 409, ничего не применяем.
    if not repository.begin_external_background_job_finalize(job_id, lease_token_hash=lease_token_hash):
        raise HTTPException(status_code=409, detail="Job lease is not active")
    try:
        result = _apply_external_result(job, result, job_id)
    except Exception:
        # apply упал: снять 'finalizing', чтобы задача не залипла (вернётся в очередь по лизу/stale)
        repository.release_external_background_job_finalize(job_id, lease_token_hash=lease_token_hash)
        raise
    ok = repository.finish_external_background_job(
        job_id,
        lease_token_hash=lease_token_hash,
        result=result,
    )
    if not ok:
        raise HTTPException(status_code=409, detail="Job lease is not active")
    if job.get("kind") == admission.KIND:
        admission.settle_notifications()
    return {"ok": True}


def _apply_external_result(job: dict[str, Any], result: dict[str, Any], job_id: int) -> dict[str, Any]:
    """Записать итог внешней задачи в базу ядра: полный (complete) или частичный (release)."""
    if job.get("kind") == "process_articles" and result.get("external_ai"):
        # Какие стадии писать, лежит в payload_json задачи (пересчёт после полного текста: только суть).
        # ИМЕННО payload_json: job приходит из get_background_job (SELECT *), поэтому ключи в нём это
        # колонки таблицы; ключа "payload" в строке нет (баг T3: чтение его молча давало {}).
        job_payload = job.get("payload_json") or {}
        result = {**result, "applied": external_ai.apply_process_result(
            result, job_id=job_id, only=job_payload.get("only"),
            recalc=job_payload.get("trigger") == summary_recalc.TRIGGER)}
    if job.get("kind") == "translate_titles" and result.get("translate_titles"):
        result = {**result, "applied": external_ai.apply_translate_result(result, job_id=job_id)}
    if job.get("kind") == "process_document" and result.get("process_document"):
        applied = documents_external.apply_document_result(result, job_id=job_id)
        # Конверт ЗАМЕНЯЕТСЯ вычищенным, а не дополняется: result_json уходит клиенту
        # через /api/jobs, и админ читает задачи любого пользователя. Карточка и факты
        # уже применены в таблицы документов, где проверяется владелец.
        result = {**documents_external.scrub_result(result), "applied": applied}
    if job.get("kind") == "scrape_source" and result.get("external_fetch"):
        result = {**result, "applied": external_fetch.apply_scrape_result(result)}
    if job.get("kind") == "reprint_review" and result.get("reprint_review"):
        result = {**result, "applied": external_ai.apply_reprint_review_result(result, job_id=job_id)}
    if job.get("kind") == "refetch_text" and result.get("kind") == "refetch_text":
        result = {**result, "applied": external_fetch.apply_refetch_text_result(result)}
    if job.get("kind") == "signal_discovery" and result.get("signal_discovery"):
        from oiltech_digest import signal_discovery, signal_search_trial

        # Конверт ЗАМЕНЯЕТСЯ итогом: кандидаты с подтверждениями и промптами весят
        # мегабайты и уже лежат в signal_training_examples: в задаче только счётчики.
        # Пробный прогон широкого поиска (#138), по задаче ядра: находки отдельно от радара, затем их «Отбор».
        trial = (job.get("payload_json") or {}).get("search_trial")
        applied = signal_discovery.apply_external_result(result, job_id=job_id, **({"trial": True} if trial else {}))
        if trial:
            applied["search_trial"] = signal_search_trial.after_search(job_id, applied, trial)
        result = {"signal_discovery": True, "applied": applied}
    if job.get("kind") == "signal_card" and result.get("signal_card"):
        # Конверт ЗАМЕНЯЕТСЯ итогом: ответы модели с цитатами уже разобраны в карточки сигналов.
        applied = signal_card.apply_result(result, job_id=job_id,
                                           signal_ids=(job.get("payload_json") or {}).get("signal_ids") or [])
        result = {"signal_card": True, "applied": applied}
    if job.get("kind") == otbor.KIND and result.get("otbor"):
        # Конверт ЗАМЕНЯЕТСЯ итогом: ответы модели уже разобраны в решения сигналов и «Ход решения» (у проверки на
        # реальных данных, #134, в таблицу проверки).
        job_payload = job.get("payload_json") or {}
        applied = otbor.apply_result(result, job_id=job_id, article_ids=job_payload.get("article_ids") or [],
                                     signal_ids=job_payload.get("signal_ids") or [],
                                     shadow=otbor.is_shadow(job_payload))
        result = {"otbor": True, "applied": applied}
    if job.get("kind") == signal_summary.KIND and result.get("signal_summary"):
        # Конверт ЗАМЕНЯЕТСЯ итогом: суть и заголовки (у подгонки текста человека: правка) уже записаны в сигналы.
        job_payload = job.get("payload_json") or {}
        applied = signal_summary.apply_result(result, job_id=job_id, signal_ids=job_payload.get("signal_ids") or [],
                                              mode=job_payload.get("mode"))
        result = {"signal_summary": True, "applied": applied}
    if job.get("kind") == signal_scores.KIND and result.get("signal_scores"):
        # Конверт ЗАМЕНЯЕТСЯ итогом: баллы уже записаны в сигналы.
        applied = signal_scores.apply_result(result, job_id=job_id,
                                             signal_ids=(job.get("payload_json") or {}).get("signal_ids") or [])
        result = {"signal_scores": True, "applied": applied}
    if job.get("kind") == feedback_agent.KIND and result.get("feedback_mark"):
        # Конверт ЗАМЕНЯЕТСЯ итогом: атрибуты из рекомендаций уже на карточке, итог в строке «сразу» отметки (ОС v2).
        applied = feedback_agent.apply_result(result, job_id=job_id,
                                              signal_ids=(job.get("payload_json") or {}).get("signal_ids") or [])
        result = {"feedback_mark": True, "applied": applied}
    if job.get("kind") == feedback_weekly.KIND and result.get("feedback_weekly"):
        # Конверт ЗАМЕНЯЕТСЯ итогом: список правил уже лежит в журнале ОС, срез закрыт (ОС v2).
        applied = feedback_weekly.apply_result(result, job_id=job_id, job_payload=job.get("payload_json") or {})
        result = {"feedback_weekly": True, "applied": applied}
    if job.get("kind") == rule_check.KIND and result.get("rule_check"):
        # Конверт ЗАМЕНЯЕТСЯ итогом: счёт автопроверки уже лежит в её прогоне (#190).
        applied = rule_check.apply_result(result, job_id=job_id, job_payload=job.get("payload_json") or {})
        result = {"rule_check": True, "applied": applied}
    # Готовность материала выпуска (#199): отмеченным «в дайджест» материалам задачи следующий шаг конвейера.
    material_readiness.after_step(job)
    return result


@app.post("/api/external-worker/jobs/{job_id}/release")
def external_worker_release(
    job_id: int,
    payload: ExternalWorkerReleaseRequest,
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    """Воркер останавливается (выкат NL) и возвращает задачу сам, не дожидаясь конца аренды.

    Сделанная часть пакета записывается, как при complete, и вычитается из задачи: при
    следующей выдаче модель не зовётся за уже оплаченное (contract.remaining_after_partial).
    Задача сразу в очереди, попытка не списывается."""
    job = repository.get_background_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    lease_token_hash = _sha256_hex(payload.lease_token)
    # Застолбить, как complete: пока пишется частичный итог, реапер аренд её не переотдаст.
    if not repository.begin_external_background_job_finalize(job_id, lease_token_hash=lease_token_hash):
        raise HTTPException(status_code=409, detail="Job lease is not active")
    original = dict(job.get("payload_json") or {})
    partial = payload.result if contract.accepts_partial(job.get("kind"), payload.result, original) else None
    reason = (payload.reason or "остановка воркера").strip()[:300]
    try:
        applied = _apply_external_result(job, partial, job_id) if partial else None
    except Exception:
        # Итог не лёг, вернуть задачу сразу и целиком: воркер уходит, ждать аренду незачем.
        repository.requeue_released_external_job(
            job_id, lease_token_hash=lease_token_hash, payload=contract.without_reservation(original),
            note=f"Возвращена воркером ({reason}); частичный итог не записан",
        )
        raise
    remaining = contract.remaining_after_partial(job.get("kind"), original, partial)
    if remaining is None:
        ok = repository.finish_external_background_job(job_id, lease_token_hash=lease_token_hash, result=applied)
    else:
        ok = repository.requeue_released_external_job(
            job_id, lease_token_hash=lease_token_hash, payload=remaining,
            note=f"Возвращена воркером ({reason}); сделано до остановки: {contract.done_count(partial)}",
        )
    if not ok:
        raise HTTPException(status_code=409, detail="Job lease is not active")
    return {"ok": True, "requeued": remaining is not None}


@app.post("/api/external-worker/jobs/{job_id}/fail")
def external_worker_fail(
    job_id: int,
    payload: ExternalWorkerFailRequest,
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    if payload.result and _fail_with_done_part(job_id, payload):
        return {"ok": True}
    ok = repository.fail_external_background_job(
        job_id,
        lease_token_hash=_sha256_hex(payload.lease_token),
        error_message=payload.error,
        retryable=payload.retryable,
        retry_delay_seconds=payload.retry_after_seconds,
    )
    if not ok:
        raise HTTPException(status_code=409, detail="Job lease is not active")
    # Окончательный сбой отправки кода: текст с кодом стирается (повторяемый: остаётся до попытки).
    if (repository.get_background_job(job_id) or {}).get("kind") == admission.KIND:
        admission.settle_notifications()
    return {"ok": True}


def _fail_with_done_part(job_id: int, payload: ExternalWorkerFailRequest) -> bool:
    """Сбой ИИ-пакета со снимком сделанного (шаг завис: external_worker.LeaseKeeper).

    Сделанное пишется и вычитается из задачи, как при release, модель не зовётся второй раз
    за оплаченное. Но попытка списывается (repository.fail_finalizing_external_job): зависание
    может сидеть в самой задаче. False: снимок не принимается (вид без частичного итога,
    пробный прогон): тогда это обычный fail."""
    job = repository.get_background_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    original = dict(job.get("payload_json") or {})
    if not contract.accepts_partial(job.get("kind"), payload.result, original):
        return False
    lease_token_hash = _sha256_hex(payload.lease_token)
    # Застолбить, как complete и release: пока пишется сделанное, реапер аренд её не переотдаст.
    if not repository.begin_external_background_job_finalize(job_id, lease_token_hash=lease_token_hash):
        raise HTTPException(status_code=409, detail="Job lease is not active")

    def fail(rest: dict[str, Any], note: str) -> bool:
        return repository.fail_finalizing_external_job(
            job_id, lease_token_hash=lease_token_hash, payload=rest, error_message=f"{payload.error}; {note}",
            retryable=payload.retryable, retry_delay_seconds=payload.retry_after_seconds,
        )

    try:
        remaining = contract.remaining_after_partial(job.get("kind"), original, payload.result)
        applied = _apply_external_result(job, payload.result, job_id)
    except Exception:
        # Снимок не лёг: задача уходит целиком, как обычный fail.
        fail(contract.without_reservation(original), "частичный итог не записан")
        raise
    if remaining is None:
        ok = repository.finish_external_background_job(job_id, lease_token_hash=lease_token_hash, result=applied)
    else:
        ok = fail(remaining, f"сделано до сбоя: {contract.done_count(payload.result)}")
    if not ok:
        raise HTTPException(status_code=409, detail="Job lease is not active")
    return True


def _stats_period(since: date = Query(...), until: date = Query(...)) -> analytics.Period:
    """Период «Статистики» из адреса: дни по Москве; неверный период отказывает 422 с текстом для человека."""
    try:
        return analytics.period(since, until)
    except analytics.BadPeriod as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@app.get("/api/stats/period")
def stats_period(
    user: dict[str, Any] = Depends(require_admin),
    period: analytics.Period = Depends(_stats_period),
) -> dict[str, Any]:
    """«Статистика» за период: сигналы, работа каждого человека, оценки, затраты, лента, источники, темы, интерес.
    Только администратору: в ответе работа каждого пользователя и деньги; гейт на API, а не только во фронте."""
    return _clean(analytics.period_stats(period))


@app.get("/api/stats/period/export")
def stats_period_export(
    user: dict[str, Any] = Depends(require_admin),
    period: analytics.Period = Depends(_stats_period),
) -> Response:
    """Та же «Статистика» книгой Excel, лист на блок экрана."""
    data = _clean(analytics.period_stats(period))
    return Response(
        stats_export.workbook(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{stats_export.filename(data)}"',
                 "Cache-Control": "no-store"},
    )


@app.get("/api/maintenance/status")
def get_maintenance_status(user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return _clean(maintenance_status())


@app.post("/api/maintenance/cleanup")
def run_maintenance_cleanup(
    payload: MaintenanceCleanupRequest,
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    if any(days is not None and not 1 <= days <= MAX_RETENTION_DAYS
           for days in (payload.background_job_days, payload.export_job_days)):
        raise HTTPException(status_code=400, detail=f"Срок хранения это целое число дней от 1 до {MAX_RETENTION_DAYS}")
    return {"ok": True, "result": _clean(maintenance_cleanup(**payload.model_dump()))}


@app.get("/api/maintenance/benchmark")
def get_maintenance_benchmark(
    iterations: int = Query(3, ge=1, le=10),
    articles_limit: int = Query(200, ge=1, le=2000),
    source_limit: int = Query(150, ge=1, le=1000),
    jobs_limit: int = Query(100, ge=1, le=1000),
    digest_limit: int = Query(100, ge=1, le=500),
    min_score: float = 0,
    warn_ms: float = Query(800, gt=0, le=10_000),
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    return _clean(
        run_readiness_benchmark(
            iterations=iterations,
            articles_limit=articles_limit,
            source_limit=source_limit,
            jobs_limit=jobs_limit,
            digest_limit=digest_limit,
            min_score=min_score,
            warn_ms=warn_ms,
        )
    )


@app.post("/api/process")
def process_articles(payload: ProcessRequest, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    client = make_client(payload.offline)
    if payload.article_ids:
        articles = repository.get_articles_by_ids(payload.article_ids, include_summary=True)
    else:
        articles = repository.get_articles_needing_pipeline(payload.limit)
    stats = process_pipeline_articles(articles, client, fetch_full=True)
    return {"pipeline": stats}


def _job_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "kind": row["kind"],
        "queue": row.get("queue_name") or "default",
        "execution_region": row.get("execution_region") or "ru",
        "capability": row.get("capability"),
        "agent_run_id": row.get("agent_run_id"),
        "status": row["status"],
        "progress": float(row.get("progress") or 0),
        "attempts": int(row.get("attempts") or 0),
        "max_attempts": int(row.get("max_attempts") or 0),
        "payload": _clean(admission.without_text(row.get("payload_json") or {})
                          if row.get("kind") == admission.KIND else row.get("payload_json") or {}),
        "result": _clean(row.get("result_json") or {}),
        "error": row.get("error_message"),
        "run_after": _clean(row.get("run_after")),
        "created_at": _clean(row.get("created_at")),
        "started_at": _clean(row.get("started_at")),
        "finished_at": _clean(row.get("finished_at")),
    }


def _get_scoped_background_job(job_id: int, user: dict[str, Any]) -> dict[str, Any] | None:
    if (user.get("role") or "user") == "admin":
        return repository.get_background_job(job_id)
    return repository.get_background_job(job_id, user_id=int(user["id"]))


def _signal_discovery_payload(payload: dict[str, Any]) -> dict[str, Any]:
    from oiltech_digest import signal_discovery

    try:
        return signal_discovery.build_external_payload(payload)
    except signal_discovery.SearchSetupError as exc:
        # Поиску GPT без годной модели задача не выдаётся (#138): падает с причиной, оплаты нет.
        raise external_ai.InvalidJobPayload(str(exc)) from exc


_EXTERNAL_PAYLOAD_BUILDERS: dict[str, Any] = {
    "process_articles": lambda payload, job_id: external_ai.build_process_articles_payload(payload, job_id=job_id),
    "translate_titles": lambda payload, job_id: external_ai.build_translate_payload(payload),
    "process_document": lambda payload, job_id: documents_external.build_document_payload(payload),
    "scrape_source": lambda payload, job_id: external_fetch.build_scrape_source_payload(int(payload["source_id"]), payload),
    "reprint_review": lambda payload, job_id: external_ai.build_reprint_review_payload(payload),
    "refetch_text": lambda payload, job_id: external_fetch.build_refetch_text_payload(payload),
    # Агенты (полоса external-agents): снимок базы для радара.
    "signal_discovery": lambda payload, job_id: _signal_discovery_payload(payload),
    # Агент «Карточка сигнала» (#96): публикации и справочники: воркеру без базы.
    "signal_card": lambda payload, job_id: signal_card.build_payload(payload),
    # Агент «Отбор» (#130): публикации, справочники и приёмщик ОС: воркеру без базы.
    "otbor": lambda payload, job_id: otbor.build_payload(payload),
    # «Суть и перевод» сигналов (#131): находки и материалы, принятые «Отбором», с его категорией и связью.
    "signal_summary": lambda payload, job_id: signal_summary.build_payload(payload),
    # Второй вызов «Карточки» (#132): публикации с полями по договорённости, критерии профилей с линейками.
    "signal_scores": lambda payload, job_id: signal_scores.build_payload(payload),
    # Агент ОС по отметке (ОС v2): карточка, публикация, отметки без имён и справочники атрибутов.
    "feedback_mark": lambda payload, job_id: feedback_agent.build_payload(payload),
    # Недельное сведение (ОС v2): разметки сигналов, отметки без имён, правила, отклонённые смыслы, прошлый список.
    "feedback_weekly": lambda payload, job_id: feedback_weekly.build_payload(payload),
    # Автопроверка правила эксперта (#190): два набора правил агента и вход строк эталона ОС.
    "rule_check": lambda payload, job_id: rule_check.build_payload(payload),
}


def _external_worker_payload(row: dict[str, Any]) -> dict[str, Any]:
    """Payload для воркера: по таблице полос (lanes.py), а не по имени очереди.

    Раньше ИИ-виды собирались только при queue_name == "external-ai": задача той же
    природы в новой полосе (external-ai-bulk) ушла бы воркеру сырым payload без статей."""
    payload = dict(row.get("payload_json") or {})
    builder = _EXTERNAL_PAYLOAD_BUILDERS.get(str(row.get("kind") or ""))
    if builder is None or not lanes.serves(row.get("queue_name"), row.get("kind")):
        return _clean(payload)
    return _clean(builder(payload, int(row["id"])))


def _score_items_by_article(conn, article_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    """Разбивка балла по критериям, по статьям: та, что у балла, который /api/articles отдаёт (тема и балл публикации,
    repository.publication_joins). У статьи с сигналом ленты разбивка его балла (_signal_score_items), у сигнала без
    балла (signal_scoring.unscored) её нет. У статьи без сигнала разбивка балла статьи, как раньше.

    Вес у балла статьи берётся из снимка критериев в балле (сессия G): с ним итог статьи и считался. Текущий вес
    после правки на экране дал бы разбивку, которая в итог не складывается. У балла до
    профилей снимка нет (или он битый): вес текущий, как раньше. Вес достаётся из снимка
    в запросе: сам снимок в каждой строке разбивки: ~0,7 КБ × пять подпунктов × до 2000
    статей ленты, мегабайты на каждое открытие ленты (ревью PR #82)."""
    if not article_ids:
        return {}
    cur = conn.cursor(row_factory=dict_row)
    # Сигнал ленты статьи по общему правилу (repository.feed_signal_order_sql), как в publication_joins и у полей
    # материала PDF (issue_material_fields).
    cur.execute(
        f"""
        SELECT DISTINCT ON (x.origin_article_id) x.origin_article_id AS article_id, x.score_band, x.otbor_decision,
               x.otbor_failure, x.filter_stage, x.score_profile, x.score_items_json, x.criteria_snapshot
        FROM signals x
        WHERE x.origin_article_id = ANY(%s) AND x.origin = '{repository.SIGNAL_ORIGIN_FEED}'
        ORDER BY x.origin_article_id, {repository.feed_signal_order_sql('x')}
        """,
        (article_ids,),
    )
    grouped: dict[int, list[dict[str, Any]]] = {}
    with_signal: set[int] = set()
    for signal in cur.fetchall():
        article_id = int(signal["article_id"])
        with_signal.add(article_id)
        items = [] if signal_scoring.unscored(signal) else _signal_score_items(signal)
        if items:
            grouped[article_id] = items
    without_signal = [article_id for article_id in article_ids if int(article_id) not in with_signal]
    if not without_signal:
        return grouped
    cur.execute(
        """
        SELECT s.article_id, sc.name,
               COALESCE(
                   (SELECT (entry->>'weight')::numeric
                    FROM jsonb_array_elements(CASE WHEN jsonb_typeof(s.criteria_snapshot) = 'array'
                                                   THEN s.criteria_snapshot ELSE '[]'::jsonb END) AS entry
                    WHERE entry->>'id' = asi.criterion_id::text
                      AND jsonb_typeof(entry->'weight') = 'number'
                    LIMIT 1),
                   sc.weight) AS weight,
               asi.final_score, asi.ai_score, asi.keyword_score, asi.rationale
        FROM article_score_items asi
        JOIN article_scores s ON s.id = asi.article_score_id
        JOIN scoring_criteria sc ON sc.id = asi.criterion_id
        WHERE s.article_id = ANY(%s)
        ORDER BY sc.sort_order, sc.id
        """,
        (without_signal,),
    )
    for row in cur.fetchall():
        grouped.setdefault(int(row["article_id"]), []).append(
            {
                "name": row["name"],
                "weight": float(row["weight"]) if row["weight"] is not None else 0.0,
                "final_score": float(row["final_score"]) if row["final_score"] is not None else 0.0,
                "ai_score": float(row["ai_score"]) if row["ai_score"] is not None else None,
                "keyword_score": float(row["keyword_score"]) if row["keyword_score"] is not None else None,
                "rationale": row["rationale"],
            }
        )
    return grouped


def _optional_float(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) else None


def _signal_score_items(signal: dict[str, Any]) -> list[dict[str, Any]]:
    """Разбивка балла сигнала ленты, как её показывает бизнес-лента (scoreBreakdown экрана радара) и PDF
    (digest_materials.criteria_of): имя и вес критерия из снимка набора на момент оценки; балл, посчитанный профилем,
    которого нет в наборах, разбивки не даёт. Критерий, который в итог не вошёл («Свежесть» без даты события в тексте),
    в разбивку не идёт: балла у него нет, и «0» в ней солгал бы."""
    if signal.get("score_profile") not in SCORING_PROFILES:
        return []
    snapshot: dict[int, dict[str, Any]] = {}
    for entry in signal.get("criteria_snapshot") or []:
        try:
            snapshot[int(entry["id"])] = entry
        except (KeyError, TypeError, ValueError):
            continue
    items = []
    for item in signal.get("score_items_json") or []:
        try:
            criterion_id = int(item["criterion_id"])
        except (KeyError, TypeError, ValueError):
            continue
        final = _optional_float(item.get("final_score"))
        if item.get("excluded") or final is None:
            continue
        criterion = snapshot.get(criterion_id) or {}
        items.append({
            "name": criterion.get("name") or item.get("name") or f"Критерий {criterion_id}",
            "weight": _optional_float(criterion.get("weight", item.get("weight"))) or 0.0,
            "final_score": final,
            "ai_score": _optional_float(item.get("ai_score")),
            "keyword_score": _optional_float(item.get("keyword_score")),
            "rationale": item.get("rationale"),
        })
    return items


def _article_payload(row: dict[str, Any]) -> dict[str, Any]:
    # Тема и балл берутся у публикации ленты (repository.publication_joins): у статьи с сигналом ленты тема сигнала
    # (корневая, родителя нет), у статьи без сигнала «родитель / тег», как раньше. Подпись балла по правилу витрин
    # (signal_scoring.label): «Дайджест» и бизнес-лента показывают один балл.
    tag = row.get("tag_name") or "Без тега"
    if row.get("parent_tag_name"):
        tag = f"{row['parent_tag_name']} / {tag}"
    score = float(row["total_score"]) if row.get("total_score") is not None else None
    # Эмодзи снимаем НА ВЫДАЧЕ, а не при вставке (решение владельца 12.09:
    # «чтобы в любой части сигнала: название, суть и так далее: не было эмодзи»).
    # Этот сериализатор: единственный шов, через который лента, поиск и карточка
    # получают текст, поэтому чистка здесь накрывает весь пользовательский показ.
    # Исходники в БД не трогаем: content_hash остаётся прежним, бэкфилл не нужен,
    # решение обратимо. Экспорт дайджеста идёт мимо: он чистится в processing/digest.py.
    return {
        "id": row["id"],
        "title": normalize.strip_emoji(row["title"]),
        "url": row["url"],
        "source": row["source_name"],
        "language": row.get("language"),
        "date": _date(row.get("published_at") or row.get("collected_at")),
        "published_at": _date(row.get("published_at")),
        "collected": _date(row.get("collected_at")),
        "future_date": normalize.is_future_date(row.get("published_at")),
        "summary": normalize.strip_emoji(row.get("summary")),
        "tag": tag,
        # Балла нет: 0, как раньше; экран «Дайджест» пишет у него «без баллов».
        "score": score if score is not None else 0,
        "rating": signal_scoring.label(score, row.get("score_band")) or "Без оценки",
        "status": row.get("status") or "new",
        "digest": (row.get("status") or "new") == "digest",
        "tag_confidence": float(row["tag_confidence"]) if row.get("tag_confidence") is not None else None,
        "tag_rationale": row.get("tag_rationale"),
        "score_explanation": row.get("score_explanation"),
        "raw_text_chars": int(row.get("raw_text_chars") or 0),
        "text_truncated": bool(row.get("text_truncated")),
        "relevant": row.get("relevant"),
        "relevance_reason": row.get("relevance_reason"),
    }


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, Json):
        return value.obj
    return value


def _date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


# =========================================================================
# Приём файлов: загрузка документа, карточка, оригинал
# =========================================================================
# Разбор идёт ИНЛАЙНОМ в этом процессе, а не фоновой задачей, и это осознанное
# отступление от спеки под срок. Основание, замер: pypdf на 299-страничном документе
# держит пик 35 МБ и 5,5 секунды, а размер файла ограничен 25 МБ. Фоновая задача
# потребовала бы локального обработчика, а тип без него не откладывается, а гибнет:
# локальный воркер заберёт задачу и терминально завалит её как неизвестную.
# Долг записан в тикете; при переезде на более мощный сервер разбор уезжает в воркер.

ATTESTATION_TEXT = (
    "Подтверждаю, что вправе загрузить этот материал и передать его в обработку, "
    "и что мне известно: его текст покидает контур для разбора моделью."
)


_FORM_TRUE = frozenset({"1", "true", "yes", "on", "t", "y"})


@app.post("/api/documents")
async def upload_document(request: Request, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Загрузка документа (поля формы file и attested). Форму эндпоинт читает сам, после проверки входа: с параметрами
    File и Form FastAPI прочитал бы её раньше зависимостей, и без входа сервер принимал бы файл до 32 МБ во временный
    файл (защита входа 16.11.2026, request_guard.py)."""
    if not config.UPLOAD_DOCS_ENABLED:
        raise HTTPException(status_code=503, detail="Приём файлов временно выключен")
    # Внешний контур выключен → отклоняем НА ВХОДЕ. Поставленная задача без внешнего
    # исполнителя не откладывается, а гибнет: её заберёт локальный воркер и завалит.
    if network_policy.route_ai_processing().execution_region != "external":
        raise HTTPException(status_code=503, detail="Внешний контур обработки недоступен, загрузка отключена")
    try:
        form = await request.form(max_files=1, max_fields=10)
    except StarletteHTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - битая форма или обрыв загрузки: 400, как отвечал FastAPI до 16.11
        raise HTTPException(status_code=400, detail="Не удалось прочитать форму загрузки") from exc
    try:
        file = form.get("file")
        if not isinstance(file, StarletteUploadFile):
            raise HTTPException(status_code=422, detail="Нет файла: поле формы file")
        if str(form.get("attested") or "").strip().lower() not in _FORM_TRUE:
            raise HTTPException(status_code=400, detail="Требуется подтверждение права на загрузку материала")
        data = await file.read()
        filename = file.filename
    finally:
        await form.close()

    if len(data) > config.UPLOAD_MAX_FILE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Файл больше {config.UPLOAD_MAX_FILE_BYTES // 1024 // 1024} МБ",
        )
    if not data:
        raise HTTPException(status_code=400, detail="Пустой файл")

    try:
        kind = doc_parsing.detect_kind(data)
    except DocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc))

    digest = hashlib.sha256(data).hexdigest()
    existing = documents_repo.document_by_hash(int(user["id"]), digest)
    if existing is not None:
        return {"ok": True, "duplicate": True, "document": _document_brief(existing)}

    try:
        parsed = doc_parsing.parse_document(data, kind)
    except DocumentError as exc:
        # Скан, пароль, повреждение: понятный отказ, а не пустая карточка. Разбор
        # документа без текстового слоя дал бы уверенную сводку из ничего.
        raise HTTPException(status_code=422, detail=str(exc))

    # Имя пользователя НЕ участвует в пути: только сгенерированное.
    storage_path = document_files.files_dir() / f"{digest}.{kind}"
    storage_path.write_bytes(data)

    document_id = documents_repo.create_document(
        owner_user_id=int(user["id"]),
        filename=(filename or "документ")[:300],
        storage_path=str(storage_path),
        kind=kind,
        size_bytes=len(data),
        content_sha256=digest,
        attestation_text=ATTESTATION_TEXT,
    )
    documents_repo.save_anchors(
        document_id, [(a.number, a.text) for a in parsed.anchors], parsed.anchor_unit
    )

    decision = network_policy.route_ai_processing()
    job = repository.create_background_job(
        "process_document",
        {"document_id": document_id},
        user_id=int(user["id"]),  # ИМЕННО поле, а не payload: видимость задач читает колонку
        queue_name=decision.queue_name,
        execution_region=decision.execution_region,
        capability=decision.capability,
    )
    documents_repo.set_status(document_id, "processing")

    document = documents_repo.get_document(document_id, int(user["id"]))
    return {"ok": True, "duplicate": False, "document": _document_brief(document), "job_id": job["id"]}


@app.get("/api/documents")
def list_documents(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    rows = documents_repo.list_documents(int(user["id"]))
    return {"ok": True, "documents": [_document_brief(row) for row in rows]}


@app.get("/api/documents/{document_id}")
def get_document(document_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    # Владелец проверяется В ЗАПРОСЕ, а не отдельной проверкой существования: копирование
    # статейного образца (там проверяют только существование, потому что статьи общие)
    # отдало бы чужой документ.
    document = documents_repo.get_document(document_id, int(user["id"]))
    if document is None:
        raise HTTPException(status_code=404, detail="Документ не найден")
    card = documents_repo.get_card(document_id)
    facts = documents_repo.get_facts(document_id)
    return {
        "ok": True,
        "document": _document_brief(document),
        "card": _clean(card) if card else None,
        "facts": [_clean(f) for f in facts],
    }


@app.get("/api/documents/{document_id}/original")
def download_document(document_id: int, user: dict[str, Any] = Depends(require_user)):
    found = document_files.stored_file(document_id, int(user["id"]))
    if found is None:
        raise HTTPException(status_code=404, detail="Файл документа не найден")
    path, name = found
    return FileResponse(path, filename=name)


@app.delete("/api/documents/{document_id}")
def delete_document(document_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    storage_path = documents_repo.delete_document(document_id, int(user["id"]))
    if storage_path is None:
        raise HTTPException(status_code=404, detail="Документ не найден")
    # Файловая система транзакцией не покрывается: строка уже удалена, файл сносим следом.
    try:
        Path(storage_path).unlink(missing_ok=True)
    except OSError:
        logger.warning("не удалось удалить файл документа %s", storage_path)
    return {"ok": True}


# --- Материалы коллег из Telegram (colleague_materials.py, бот на NL) ------------------------


class ExternalWorkerHelloRequest(BaseModel):
    worker_id: str


def _record_bot(worker_id: str, build: str | None, contract_header: str | None) -> None:
    # Бот задач не берёт, но отмечается в ядре, как воркер: так выкат NL (worker-versions --self)
    # видит, что контейнер бота поднялся новой сборкой.
    try:
        repository.record_external_consumer(
            worker_id, queues=[], build=(build or "").strip()[:64] or None,
            contract_number=contract.parse_contract(contract_header),
        )
    except Exception:  # noqa: BLE001 - учёт версий не должен мешать приёму материала
        logger.warning("external_consumer_record_failed worker=%s", worker_id, exc_info=True)


@app.post("/api/external-worker/materials/hello")
def external_worker_materials_hello(
    payload: ExternalWorkerHelloRequest,
    x_worker_build: str | None = Header(default=None),
    x_worker_contract: str | None = Header(default=None),
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    _record_bot(payload.worker_id, x_worker_build, x_worker_contract)
    return {"ok": True}


@app.post("/api/external-worker/materials")
async def external_worker_save_material(
    material: str = Form(...),
    worker_id: str = Form(...),
    file: UploadFile | None = File(default=None),
    x_worker_build: str | None = Header(default=None),
    x_worker_contract: str | None = Header(default=None),
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    _record_bot(worker_id, x_worker_build, x_worker_contract)
    try:
        data = json.loads(material)
    except ValueError:
        raise HTTPException(status_code=400, detail="material: не JSON") from None
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="material: ожидается объект")
    content = await file.read() if file is not None else b""
    if file is not None and not content:
        raise HTTPException(status_code=400, detail="Пустой файл")
    if len(content) > config.TG_MATERIALS_MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail=f"Файл больше {config.TG_MATERIALS_MAX_FILE_BYTES // 1024 // 1024} МБ")
    try:
        fields = colleague_materials.validate(data, has_file=bool(content))
    except colleague_materials.InvalidMaterial as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    # Номер автора связан с учёткой: у материала те же потолки учётки, что у формы кабинета (общий счёт), сверх 429 с
    # Retry-After; бот покажет текст и предложит отправить позже.
    owner = telegram_links_store.user_of_telegram(int(fields["tg_user_id"]))
    try:
        row, created = cabinet_materials.save_from_bot(
            fields, (file.filename or "файл", content) if content and file is not None else None,
            int(owner["id"]) if owner else None)
    except cabinet_materials.TooMany as exc:
        raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after)}) from None
    if created:
        # Сбой после записи приём не ломает: материал записан, автору важен ответ бота. Номер Telegram автора связан с
        # учёткой: материал сразу её, и это её действие в «Интересе». Сигнал третьего происхождения (#131) решит
        # «Отбор»; не завёлся: его заведёт команда накопленных (otbor-materials).
        try:
            telegram_links_store.bind_material(int(row["id"]), fields.get("tg_user_id"))
            owner = telegram_links_store.user_of_telegram(int(fields["tg_user_id"]))
            interest.record(int(owner["id"]) if owner else None, "material_sent", "bot",
                            tg_user_id=int(fields["tg_user_id"]))
        except Exception:  # noqa: BLE001 - связка и интерес не главное в приёме
            logger.exception("material_owner_failed material_id=%s", row.get("id"))
        try:
            row = {**row, "signal_id": material_signals.to_signal(row)}
        except Exception:  # noqa: BLE001 - материал уже принят, автору важен ответ бота
            logger.exception("material_signal_failed material_id=%s", row.get("id"))
    return {"ok": True, "created": created, "material": _clean(colleague_materials.brief(row))}


@app.get("/api/external-worker/materials/notices")
def external_worker_material_notices(
    limit: int = Query(default=20, ge=1, le=100),
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    """Итоги «Отбора» по материалам, которых авторы ещё не получили (#131): бот отвечает в чате материала."""
    return {"ok": True, "notices": material_signals.pending_notices(limit=limit)}


class MaterialNoticeSent(BaseModel):
    material_id: int
    outcome: str = Field(min_length=1, max_length=100)


@app.post("/api/external-worker/materials/notices")
def external_worker_material_notice_sent(
    payload: MaterialNoticeSent,
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    """Бот доставил итог автору: этот итог второй раз не уходит."""
    if not material_signals.mark_notified(payload.material_id, payload.outcome):
        raise HTTPException(status_code=404, detail="Материала нет")
    return {"ok": True}


@app.get("/api/external-worker/materials")
def external_worker_list_materials(
    tg_user_id: int,
    limit: int = Query(default=10, ge=1, le=20),
    offset: int = Query(default=0, ge=0),
    _: None = Depends(require_external_worker),
) -> dict[str, Any]:
    """История материалов автора со статусом, страницами: для команды бота /history."""
    rows = colleague_materials.list_materials(limit=limit, tg_user_id=tg_user_id, offset=offset)
    return {"ok": True, "materials": [_clean(colleague_materials.brief(row)) for row in rows],
            "total": colleague_materials.count_materials(tg_user_id=tg_user_id)}


class ColleagueMaterialPatch(BaseModel):
    """Правка материала коллеги на платформе: только поля карточки, без типа и файла."""

    title: str | None = None
    description: str | None = None
    url: str | None = None
    companies: list[str] | None = None
    verdict: str | None = None
    verdict_comment: str | None = None


@app.patch("/api/materials/{material_id}")
def update_colleague_material(
    material_id: int,
    payload: ColleagueMaterialPatch,
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Правка материала из бота на платформе (решение владельца 23.10): только админ, проверки как у бота."""
    try:
        row = colleague_materials.update_material(material_id, payload.model_dump(exclude_unset=True),
                                                  user_id=int(user["id"]))
    except colleague_materials.InvalidMaterial as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Материал не найден")
    return {"ok": True, "material": _clean(colleague_materials.brief(row))}


@app.delete("/api/materials/{material_id}")
def delete_colleague_material(material_id: int, _: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Удаление материала из бота на платформе (решение владельца 23.10): только админ. Сигнал материала уходит в
    архив; выбранный «в дайджест»: отказ 409 с объяснением (ревью PR #155)."""
    try:
        deleted = colleague_materials.delete_material(material_id)
    except colleague_materials.MaterialInDigest as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Материал не найден")
    return {"ok": True}


@app.get("/api/materials/{material_id}/file")
def download_colleague_material_file(material_id: int, user: dict[str, Any] = Depends(require_user)):
    found = colleague_materials.stored_file(material_id, int(user["id"]))
    if found is None:
        raise HTTPException(status_code=404, detail="Файла у материала нет")
    # Тип и имя задаёт сервер: имя файла от человека не выбирает, чем браузер посчитает ответ.
    path, name = found
    return FileResponse(path, media_type=colleague_materials.download_type(path), filename=name)


def _document_brief(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {}
    return _clean({
        "id": row.get("id"),
        "filename": row.get("filename"),
        "kind": row.get("kind"),
        "size_bytes": row.get("size_bytes"),
        "status": row.get("status"),
        "error_message": row.get("error_message"),
        "anchor_unit": row.get("anchor_unit"),
        "anchor_count": row.get("anchor_count"),
        # Сколько якорей без текста. На реальном заключении экспертизы это 67 страниц
        # из 107: пользователь обязан видеть, что часть документа не прочитана,
        # иначе полнота карточки выглядит выше, чем она есть.
        "empty_anchors": row.get("empty_anchors"),
        "text_chars": row.get("text_chars"),
        "essence": row.get("essence"),
        "doc_type": row.get("doc_type"),
        "publisher": row.get("publisher"),
        "fact_count": row.get("fact_count"),
        "created_at": row.get("created_at"),
    })

