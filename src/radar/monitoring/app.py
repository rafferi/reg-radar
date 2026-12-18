"""ASGI-точка входа для запуска API мониторинга через `uvicorn radar.monitoring.app:app`."""

from __future__ import annotations

from radar.monitoring.router import create_monitoring_app

app = create_monitoring_app()
