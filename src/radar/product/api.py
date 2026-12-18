from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from typing import Literal
from html import escape
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from radar.core.config import Settings
from radar.core.logging import configure_logging
from radar.monitoring.router import create_monitoring_app
from radar.analysis.schemas import CompanyProfile
from radar.product.profiles import ProfileConflict, ProfileResponse, ProfileUpdate
from radar.product.service import ProductService, build_service, regulation_response
from radar.regulation.parser import RegulationParseError
from radar.regulation.store import RegulationIndexingError, RegulationStoreError

MAX_REGULATION_BYTES = 5 * 1024 * 1024


def problem(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message, "details": None})


def date_range(start: date | None, end: date | None) -> None:
    if start and end and start > end:
        raise problem(400, "INVALID_PERIOD", "Дата начала позже даты окончания")


def _inline(value: str | None) -> str:
    text = escape(" ".join((value or "").split()), quote=False)
    return "".join("\\" + c if c in "\\\x60*_{}[]()#+!|~-" else c for c in text)


def _source(value: str) -> str:
    try:
        url = urlsplit(value)
        if (url.scheme in ("http", "https") and url.hostname and url.username is None
                and not any(c.isspace() or c in "<>" or ord(c) < 32 for c in value)):
            return f"<{value}>"
    except ValueError:
        pass
    return "Недоступна"


def markdown_report(cards: list[dict], start: date, end: date) -> str:
    lines = ["# Сводка регуляторного радара", f"Период: {start} — {end}", ""]
    if not cards:
        lines.append("Публикации за выбранный период отсутствуют.")
    for card in cards:
        lines.extend((f"## {_inline(card['title'])}", f"- Источник: {_inline(card['source_name'])}",
                      f"- Оригинал: {_source(card['source_url'])}", f"- Дата: {card['published_on']}",
                      f"- Редакция публикации: {card['revision']}",
                      f"- Версия регламента: {_inline(card['regulation_version']) or '—'}",
                      f"- Статус: {card['processing_status']}; решение: {card['decision'] or '—'}"))
        for label, key in (("Тема", "topic"), ("Резюме", "summary"), ("Причина", "reason")):
            if card[key]:
                lines.append(f"- {label}: {_inline(card[key])}")
        for match in card["matches"]:
            lines.extend((f"### Пункт {_inline(match['clause_id'])} — {_inline(match['process'])}",
                          f"- Цитата публикации: {_inline(match['publication_quote'])}",
                          f"- Цитата регламента: {_inline(match['clause_quote'])}",
                          f"- Рекомендуемое действие: {_inline(match['action'])}"))
        lines.append("")
    return "\n".join(lines) + "\n"


def create_app(service: ProductService | None = None, *, start_worker: bool = True) -> FastAPI:
    settings = Settings()
    if service is None:
        configure_logging(settings)
        service = build_service(settings)

    app = create_monitoring_app(repository=service.monitoring,
                                cors_origins=[x.strip() for x in settings.cors_origins.split(",") if x.strip()])
    app.title = "Регуляторный радар — API"
    app.description = "Публикации, регламенты, анализ, мониторинг и сводки."
    app.state.product = service

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_worker:
            service.start_worker()
        try:
            yield
        finally:
            if start_worker:
                service.stop_worker()
    app.router.lifespan_context = lifespan

    @app.exception_handler(HTTPException)
    async def handle_http(_request: Request, exc: HTTPException) -> JSONResponse:
        body = exc.detail if isinstance(exc.detail, dict) else {
            "code": "HTTP_ERROR", "message": str(exc.detail), "details": None,
        }
        return JSONResponse(status_code=exc.status_code, content={"error": body})

    @app.exception_handler(Exception)
    async def handle_unexpected(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=503, content={"error": {
            "code": "SERVICE_UNAVAILABLE", "message": "Сервис временно недоступен", "details": None,
        }})

    @app.get("/profile")
    def profile() -> ProfileResponse:
        return ProfileResponse.from_snapshot(service.profile_snapshot)

    @app.put("/profile")
    def update_profile(data: ProfileUpdate) -> ProfileResponse:
        if not data.version:
            raise problem(409, "PROFILE_CONFLICT", "Сначала загрузите актуальную версию профиля.")
        updated = CompanyProfile.model_validate(data.model_dump(exclude={"version"}))
        try:
            snapshot = service.update_profile(updated, data.version)
        except ProfileConflict as exc:
            raise problem(409, "PROFILE_CONFLICT", "Профиль изменился. Загрузите актуальную версию.") from exc
        return ProfileResponse.from_snapshot(snapshot)

    @app.get("/publications")
    def list_publications(
        start: date | None = Query(None, alias="from"),
        end: date | None = Query(None, alias="to"),
        source: str | None = None,
        decision: Literal["relevant", "irrelevant", "needs_review"] | None = None,
    ):
        date_range(start, end)
        return service.feed(start=start, end=end, source=source, decision=decision)

    @app.post("/publications/collect", status_code=202)
    def collect():
        return service.enqueue()

    @app.get("/jobs/{id}")
    def job(id: str):
        result = service.repo.job(id)
        if result is None:
            raise problem(404, "JOB_NOT_FOUND", "Задание не найдено")
        return result

    @app.get("/publications/{id}")
    def publication(id: str, revision: int | None = Query(None, ge=1),
                    regulation_version: str | None = None):
        if not id.isascii() or not id.isdigit() or len(id) > 10 or int(id) > 2147483647:
            raise problem(404, "PUBLICATION_NOT_FOUND", "Публикация не найдена")
        pub = service.publications.get_publication(int(id))
        if pub is None:
            raise problem(404, "PUBLICATION_NOT_FOUND", "Публикация не найдена")
        rev = pub.latest_revision if revision is None else next(
            (r for r in pub.revisions if r.revision == revision), None)
        if rev is None:
            raise problem(404, "REVISION_NOT_FOUND", "Редакция не найдена")
        card = service.card(pub, rev, version=regulation_version)
        if card is None:
            raise problem(404, "ANALYSIS_NOT_FOUND", "Анализ для указанной версии не найден")
        return card

    def retry_target(id: int, revision: int | None = None, regulation_version: str | None = None):
        pub = service.publications.get_publication(id)
        if not pub or not pub.latest_revision:
            raise problem(404, "PUBLICATION_NOT_FOUND", "Публикация не найдена")
        version = service.regulations.get_active_version()
        if not version:
            raise problem(409, "NO_REGULATION", "Загрузите регламент")
        if (revision is not None and revision != pub.latest_revision.revision) or (
                regulation_version is not None and regulation_version != version.version):
            raise problem(409, "STALE_REVISION", "Откройте актуальную карточку")
        return pub.latest_revision.id, service.config_key(version)

    @app.get("/publications/{id}/attempts")
    def attempts(id: int, revision: int | None = None, regulation_version: str | None = None):
        return service.repo.history(*retry_target(id, revision, regulation_version))

    @app.post("/publications/{id}/retry", status_code=202)
    def retry(id: int, revision: int = Query(ge=1), regulation_version: str | None = None):
        if not service.analysis_lock.acquire(blocking=False):
            raise problem(409, "BUSY", "Идёт обработка публикаций. Повторите позже.")
        try:
            rev_id, key = retry_target(id, revision, regulation_version)
            pub = service.publications.get_publication(id)
            if not pub or pub.latest_revision.id != rev_id or pub.latest_revision.revision != revision:
                raise problem(409, "STALE_REVISION", "Откройте последнюю редакцию")
            if not service.analyzer:
                raise problem(409, "NO_MODEL", "Проверьте настройки GigaChat")
            if service.analyzer.retry_after:
                raise problem(429, "COOLDOWN", f"Повторите через {service.analyzer.retry_after} с.")
            if not service.repo.queue_retry(rev_id, key):
                raise problem(409, "NO_FAILURE", "Повтор доступен только после ошибки анализа")
            service.wake.set()
            return service.card(pub, pub.latest_revision)
        finally:
            service.analysis_lock.release()

    @app.get("/regulations")
    def list_regulations():
        return [regulation_response(v) for v in service.regulations.list_versions()]

    @app.post("/regulations", status_code=201)
    def upload_regulation(file: UploadFile, name: str = Form(..., min_length=1, max_length=255),
                          version: str = Form(..., min_length=1, max_length=255)):
        name, version = name.strip(), version.strip()
        if not name or not version or "/" in version or "\\" in version:
            raise problem(422, "INVALID_REGULATION", "Укажите название и корректный номер версии")
        try:
            raw = file.file.read(MAX_REGULATION_BYTES + 1)
        finally:
            file.file.close()
        if len(raw) > MAX_REGULATION_BYTES:
            raise problem(413, "FILE_TOO_LARGE", "Максимальный размер Markdown — 5 МБ")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise problem(400, "INVALID_ENCODING", "Используйте Markdown в кодировке UTF-8")
        if not text.strip():
            raise problem(400, "EMPTY_REGULATION", "Регламент пуст")
        existing = service.regulations.get_version(version)
        if existing is not None and existing.status in ("active", "inactive"):
            raise problem(409, "VERSION_CONFLICT", "Такая версия уже существует")
        try:
            record = service.regulations.upload_markdown(text, version=version, name=name)
        except (RegulationParseError, ValueError):
            raise problem(400, "INVALID_MARKDOWN", "Проверьте нумерацию и текст пунктов регламента")
        except RegulationIndexingError:
            raise problem(503, "INDEX_FAILED", "Не удалось построить индекс регламента")
        except RegulationStoreError:
            raise problem(409, "VERSION_CONFLICT", "Версия занята или уже существует")
        service.wake.set()
        return regulation_response(record)

    @app.get("/regulations/{version}")
    def regulation(version: str):
        record = service.regulations.get_version(version)
        if record is None:
            raise problem(404, "REGULATION_NOT_FOUND", "Версия регламента не найдена")
        return regulation_response(record)

    @app.get("/reports")
    def report(start: date = Query(..., alias="from"), end: date = Query(..., alias="to")):
        date_range(start, end)
        content = markdown_report(service.feed(start=start, end=end), start, end)
        return Response(content, media_type="text/markdown",
                        headers={"Content-Disposition": f'attachment; filename="reg-radar-{start}-{end}.md"'})

    return app

