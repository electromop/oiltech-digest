"""Клиент ядра для бота кабинета на внешнем узле: запросы к точкам /api/external-worker/* с токеном воркера.

Материалы коллег (запись, история, итоги), связка номера Telegram, открытые поля карточки, личный блок, очередь
сообщений бота, канал сигналов (посты и кнопки оценки) и события интереса. Ядро отвечает только открытыми полями и
числами: почты и текстов обратной связи в ответах нет."""

from __future__ import annotations

import json
from typing import Any

import requests

from oiltech_digest import config, contract


class CoreError(RuntimeError):
    """Ядро не приняло материал. retryable: сбой связи или ядра, а не отказ по существу."""

    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


class CoreClient:
    def __init__(self, core_api_url: str, token: str, worker_id: str) -> None:
        if not core_api_url:
            raise ValueError("CORE_API_URL is required for tg-materials-bot")
        if not token:
            raise ValueError("EXTERNAL_WORKER_TOKEN is required for tg-materials-bot")
        self.url = core_api_url.rstrip("/")
        self.worker_id = worker_id
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            contract.HEADER_BUILD: config.OILTECH_BUILD,
            contract.HEADER_CONTRACT: str(contract.CONTRACT),
        })

    def hello(self) -> None:
        response = self.session.post(f"{self.url}/api/external-worker/materials/hello",
                                     json={"worker_id": self.worker_id}, timeout=20)
        response.raise_for_status()

    def save(self, material: dict[str, Any], file: tuple[str, bytes] | None) -> dict[str, Any]:
        files = {"file": (file[0], file[1], "application/octet-stream")} if file else None
        try:
            response = self.session.post(
                f"{self.url}/api/external-worker/materials",
                data={"material": json.dumps(material, ensure_ascii=False), "worker_id": self.worker_id},
                files=files, timeout=120,
            )
        except requests.RequestException as exc:
            raise CoreError(f"платформа недоступна ({type(exc).__name__})", retryable=True) from None
        if response.status_code == 200:
            return response.json()["material"]
        try:
            detail = str(response.json().get("detail") or "")
        except ValueError:
            detail = ""
        retryable = response.status_code >= 500 or response.status_code in {401, 408, 429}
        raise CoreError(detail or f"платформа ответила {response.status_code}", retryable=retryable)

    def linked(self, tg_user_id: int) -> bool:
        """Связан ли номер Telegram с допущенной учёткой платформы."""
        response = self.session.get(f"{self.url}/api/external-worker/cabinet/person",
                                    params={"tg_user_id": tg_user_id}, timeout=10)
        response.raise_for_status()
        return bool(response.json().get("linked"))

    def shared_card(self, tg_user_id: int, signal_id: int) -> dict[str, Any] | None:
        """Открытые поля карточки для «Отправить коллеге»; номер не связан или карточки нет в витринах: None."""
        response = self.session.get(f"{self.url}/api/external-worker/cabinet/card",
                                    params={"tg_user_id": tg_user_id, "signal_id": signal_id}, timeout=10)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()["card"]

    def history(self, tg_user_id: int, limit: int = 10, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
        """Материалы автора, новые первыми, и сколько их всего; ядро старее бота total не отдаёт: тогда счёт по странице."""
        response = self.session.get(f"{self.url}/api/external-worker/materials",
                                    params={"tg_user_id": tg_user_id, "limit": limit, "offset": offset}, timeout=20)
        response.raise_for_status()
        body = response.json()
        return body["materials"], int(body.get("total", len(body["materials"])))

    # --- кабинет: личный блок, очередь сообщений, канал, события интереса --------------------------------------------

    def block(self, tg_user_id: int, kind: str) -> dict[str, Any] | None:
        """Личный блок по кнопке сводки недели; номер не связан: None. Ответ на нажатие Telegram ждёт около 15 с: ядро
        ждём до 3 с на соединение и до 8 с на ответ, медленное обрывается, и нажавший слышит «нажмите ещё раз», а не
        тишину."""
        response = self.session.get(f"{self.url}/api/external-worker/cabinet/block",
                                    params={"tg_user_id": tg_user_id, "kind": kind}, timeout=(3, 8))
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()["block"]

    def outbox_claim(self, limit: int = 10) -> list[dict[str, Any]]:
        """Что отправить сейчас: сводка недели в группы и личные уведомления (тихие часы ядро уже соблюло)."""
        response = self.session.post(f"{self.url}/api/external-worker/bot/outbox/claim", params={"limit": limit},
                                     timeout=30)
        response.raise_for_status()
        return response.json()["items"]

    def outbox_done(self, item_id: int, status: str, result: dict[str, Any] | None = None) -> None:
        response = self.session.post(f"{self.url}/api/external-worker/bot/outbox/{int(item_id)}",
                                     json={"status": status, "result": result or {}}, timeout=20)
        response.raise_for_status()

    def channel_tasks(self, limit: int = 5) -> list[dict[str, Any]]:
        """Что сделать с каналом сигналов: убрать, поправить, опубликовать посты."""
        response = self.session.get(f"{self.url}/api/external-worker/channel/tasks", params={"limit": limit},
                                    timeout=30)
        response.raise_for_status()
        return response.json()["tasks"]

    def channel_done(self, signal_id: int, op: str, *, ok: bool, chat_id: int | None = None,
                     message_id: int | None = None, version: str | None = None) -> None:
        response = self.session.post(f"{self.url}/api/external-worker/channel/posts", timeout=20, json={
            "signal_id": signal_id, "op": op, "ok": ok, "chat_id": chat_id, "message_id": message_id,
            "version": version})
        response.raise_for_status()

    def channel_press(self, tg_user_id: int, signal_id: int, verdict: str, confirmed: bool = False) -> dict[str, Any]:
        """Кнопка оценки под постом: отметка от учётки нажавшего; без связки, по снятой карточке, сверх лимита или «Шум»
        администратора без подтверждения: saved False."""
        response = self.session.post(f"{self.url}/api/external-worker/channel/feedback", timeout=20, json={
            "tg_user_id": tg_user_id, "signal_id": signal_id, "verdict": verdict, "confirmed": confirmed})
        response.raise_for_status()
        return response.json()

    def events(self, events: list[dict[str, Any]]) -> None:
        """События интереса от бота пачкой; сбой не роняет действие человека."""
        if not events:
            return
        response = self.session.post(f"{self.url}/api/external-worker/bot/events", json={"events": events},
                                     timeout=15)
        response.raise_for_status()

    def bot_messages(self, messages: list[dict[str, Any]]) -> None:
        """Публичные сообщения бота в группах (карточка материала): реакции на них идут в «Интерес»."""
        if not messages:
            return
        response = self.session.post(f"{self.url}/api/external-worker/bot/messages", json={"messages": messages},
                                     timeout=15)
        response.raise_for_status()
