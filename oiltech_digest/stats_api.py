"""Адреса вкладок «Сигналы», «Карта мира», «Взаимодействия» экрана «Статистика» и списка сигналов за элементом
графика. Только администратору, как вся «Статистика»: гейт на API, а не только во фронте."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from oiltech_digest.api_access import require_admin
from oiltech_digest.db import analytics, analytics_signals

router = APIRouter()


def _period(since: date = Query(...), until: date = Query(...)) -> analytics.Period:
    try:
        return analytics.period(since, until)
    except analytics.BadPeriod as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _filters(showcase: str | None = Query(None, max_length=20), country: str | None = Query(None, max_length=100),
             theme: str | None = Query(None, max_length=200)) -> analytics_signals.Filters:
    try:
        return analytics_signals.filters(showcase, country, theme)
    except analytics_signals.BadRequest as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/api/stats/analysis")
def stats_analysis(user: dict[str, Any] = Depends(require_admin), period: analytics.Period = Depends(_period),
                   filters: analytics_signals.Filters = Depends(_filters)) -> dict[str, Any]:
    """Сигналы витрин за период с фильтрами сверху: конвейер, источники, темы, технологии, согласие, страны, связи."""
    try:
        return analytics_signals.analysis(period, filters)
    except analytics_signals.BadRequest as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/api/stats/analysis/signals")
def stats_analysis_signals(
    user: dict[str, Any] = Depends(require_admin),
    period: analytics.Period = Depends(_period),
    filters: analytics_signals.Filters = Depends(_filters),
    stage: str | None = Query(None, max_length=20),
    source: int | None = Query(None, ge=1),
    origin: str | None = Query(None, max_length=20),
    cell_theme: str | None = Query(None, max_length=200),
    bucket: str | None = Query(None, max_length=20),
    tech_class: str | None = Query(None, max_length=100),
    maturity: str | None = Query(None, max_length=40),
    verdict_group: str | None = Query(None, max_length=20),
    step: str | None = Query(None, max_length=20),
    in_country: str | None = Query(None, max_length=100),
    company: str | None = Query(None, max_length=200),
    partner: str | None = Query(None, max_length=200),
    q: str | None = Query(None, max_length=200),
    sort: Literal["new", "score"] = "new",
    offset: int = Query(0, ge=0, le=100_000),
) -> dict[str, Any]:
    """Сигналы за элементом графика (ровно один вид элемента) постранично, с полями карточки."""
    element = analytics_signals.Element(
        stage=stage, source=source, origin=origin, theme=cell_theme, bucket=bucket, tech_class=tech_class,
        maturity=maturity, verdict_group=verdict_group, step=step, country=in_country, company=company,
        partner=partner)
    try:
        return analytics_signals.signals(period, filters, element, q=q, sort=sort, offset=offset)
    except analytics_signals.BadRequest as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
