"""FastAPI-роутер для статусов источников, настроек сервиса и уведомлений.

Спроектирован так, чтобы:
1. Подключаться одной строкой `app.include_router(build_monitoring_router(...))` в общий FastAPI Кости.
2. Позволять автономный запуск и тестирование через `create_monitoring_app(...)`.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from radar.monitoring.schemas import (
    ErrorEnvelope,
    ErrorProblem,
    NotificationResponse,
    ServiceSettingsPatch,
    ServiceSettingsSchema,
    SourceStatusResponse,
)
from radar.monitoring.storage import MonitoringRepository


def _error_response(
    status_code: int,
    *,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    payload = ErrorEnvelope(error=ErrorProblem(code=code, message=message, details=details))
    return JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"))


def build_monitoring_router(
    repository: MonitoringRepository,
    *,
    on_settings_updated: Callable[[ServiceSettingsSchema], None] | None = None,
) -> APIRouter:
    """Создать FastAPI-роутер с маршрутами `/sources/status`, `/settings` и `/notifications`."""
    router = APIRouter(tags=["monitoring"])

    @router.get(
        "/sources/status",
        response_model=list[SourceStatusResponse],
        summary="Статус источников мониторинга",
    )
    def get_sources_status() -> list[SourceStatusResponse]:
        return repository.get_sources_status()

    @router.get(
        "/settings",
        response_model=ServiceSettingsSchema,
        summary="Получить настройки мониторинга",
    )
    def get_settings() -> ServiceSettingsSchema:
        return repository.get_settings()

    @router.patch(
        "/settings",
        response_model=ServiceSettingsSchema,
        summary="Частично обновить настройки мониторинга",
    )
    def patch_settings(patch: ServiceSettingsPatch) -> ServiceSettingsSchema:
        updated = repository.update_settings(patch)
        if on_settings_updated is not None:
            on_settings_updated(updated)
        return updated

    @router.get(
        "/notifications",
        response_model=list[NotificationResponse],
        summary="Список уведомлений о значимых и спорных публикациях",
    )
    def list_notifications(
        unread_only: bool = Query(default=False, description="Показать только непрочитанные уведомления"),
        limit: int = Query(default=100, ge=1, le=500, description="Максимальное число уведомлений"),
    ) -> list[NotificationResponse]:
        return repository.list_notifications(unread_only=unread_only, limit=limit)

    @router.patch(
        "/notifications/{notification_id}/read",
        response_model=NotificationResponse,
        responses={404: {"model": ErrorEnvelope}},
        summary="Отметить уведомление прочитанным",
    )
    def mark_notification_read(notification_id: str) -> NotificationResponse | JSONResponse:
        updated = repository.mark_notification_read(notification_id)
        if updated is None:
            return _error_response(
                404,
                code="NOTIFICATION_NOT_FOUND",
                message="Уведомление не найдено",
                details={"notification_id": notification_id},
            )
        return updated

    return router


def create_monitoring_app(
    *,
    repository: MonitoringRepository | None = None,
    database_url: str | None = None,
    cors_origins: list[str] | None = None,
    on_settings_updated: Callable[[ServiceSettingsSchema], None] | None = None,
) -> FastAPI:
    """Создать автономное FastAPI-приложение с маршрутами мониторинга, `/health` и CORS."""
    resolved_url = database_url or os.getenv("DATABASE_URL", "sqlite:///data/local/reg_radar.db")
    repo = repository or MonitoringRepository(resolved_url)
    repo.init_db()

    app = FastAPI(
        title="Регуляторный радар — API мониторинга",
        version="0.1.0",
        description="Статусы источников, настройки расписания и уведомления.",
    )

    origins = cors_origins
    if origins is None:
        raw_origins = os.getenv("CORS_ORIGINS", "http://localhost:5173")
        origins = [item.strip() for item in raw_origins.split(",") if item.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins or ["http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(RequestValidationError)
    async def _validation_exception_handler(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        safe_errors = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "")),
                "type": str(err.get("type", "")),
            }
            for err in exc.errors()
        ]
        return _error_response(
            422,
            code="VALIDATION_ERROR",
            message="Некорректные параметры запроса",
            details={"errors": safe_errors},
        )

    @app.get("/health", summary="Проверка доступности сервиса")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(
        build_monitoring_router(repo, on_settings_updated=on_settings_updated),
    )
    app.state.monitoring_repository = repo
    return app
