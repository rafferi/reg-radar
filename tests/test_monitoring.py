"""Тесты API статусов источников, настроек, уведомлений и планировщика APScheduler."""

from __future__ import annotations

import threading
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient
from radar.ingest import (
    CbrAdapter,
    FileArtifactStore,
    PublicationRepository,
    SourceFetchError,
    canonicalize_url,
)
from radar.ingest.__main__ import publication_to_analysis_input_dict
from radar.monitoring import (
    MonitoringRepository,
    RadarScheduler,
    ServiceSettingsPatch,
    create_monitoring_app,
)


def test_sources_status_preserves_last_success_after_failure() -> None:
    repo = MonitoringRepository("sqlite:///:memory:")
    repo.init_db()
    app = create_monitoring_app(repository=repo)
    client = TestClient(app)

    try:
        # 1. До первых запусков оба известных источника присутствуют с пустыми датами
        resp0 = client.get("/sources/status")
        assert resp0.status_code == 200
        items0 = {item["source"]: item for item in resp0.json()}
        assert set(items0.keys()) == {"cbr", "pravo"}
        assert items0["cbr"]["last_attempt"] is None
        assert items0["cbr"]["last_success"] is None
        assert items0["cbr"]["documents_found"] == 0
        assert items0["cbr"]["error"] is None

        # 2. Успешный запуск для cbr
        run1 = repo.start_run(source="cbr", source_name="Банк России")
        repo.finish_run(run1.id, status="completed", documents_found=4, created_count=2)

        resp1 = client.get("/sources/status")
        assert resp1.status_code == 200
        cbr1 = next(x for x in resp1.json() if x["source"] == "cbr")
        assert cbr1["last_attempt"] is not None
        assert cbr1["last_success"] is not None
        assert cbr1["documents_found"] == 4
        assert cbr1["error"] is None
        prev_success = cbr1["last_success"]

        # 3. Следующий запуск для cbr упал — ошибка видна, но last_success сохраняется!
        run2 = repo.start_run(source="cbr", source_name="Банк России")
        repo.finish_run(run2.id, status="failed", documents_found=0, error_message="HTTP 503 от cbr.ru")

        resp2 = client.get("/sources/status")
        assert resp2.status_code == 200
        cbr2 = next(x for x in resp2.json() if x["source"] == "cbr")
        assert cbr2["last_success"] == prev_success
        assert cbr2["error"] == "HTTP 503 от cbr.ru"
        assert cbr2["documents_found"] == 0
    finally:
        repo.close()


def test_settings_api_validation_and_persistence_across_restart(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'settings.db').as_posix()}"

    # Первый запуск приложения: обновляем настройки
    repo1 = MonitoringRepository(db_url)
    repo1.init_db()
    client1 = TestClient(create_monitoring_app(repository=repo1))
    try:
        initial = client1.get("/settings")
        assert initial.status_code == 200
        assert initial.json()["interval_seconds"] >= 60

        patched = client1.patch(
            "/settings",
            json={
                "interval_seconds": 900,
                "timezone": "Asia/Yekaterinburg",
                "sources": ["cbr"],
                "notifications_enabled": False,
            },
        )
        assert patched.status_code == 200
        assert patched.json() == {
            "interval_seconds": 900,
            "timezone": "Asia/Yekaterinburg",
            "sources": ["cbr"],
            "notifications_enabled": False,
        }

        # Ошибки валидации возвращают единый формат {"error": {...}}
        bad_interval = client1.patch("/settings", json={"interval_seconds": 10})
        assert bad_interval.status_code == 422
        assert bad_interval.json()["error"]["code"] == "VALIDATION_ERROR"

        bad_tz = client1.patch("/settings", json={"timezone": "Mars/Phobos"})
        assert bad_tz.status_code == 422

        bad_source = client1.patch("/settings", json={"sources": ["unknown_site"]})
        assert bad_source.status_code == 422

        empty_patch = client1.patch("/settings", json={})
        assert empty_patch.status_code == 422
    finally:
        repo1.close()

    # Имитируем перезапуск: открываем новый репозиторий на той же БД
    repo2 = MonitoringRepository(db_url)
    repo2.init_db()
    client2 = TestClient(create_monitoring_app(repository=repo2))
    try:
        after_restart = client2.get("/settings")
        assert after_restart.status_code == 200
        assert after_restart.json() == {
            "interval_seconds": 900,
            "timezone": "Asia/Yekaterinburg",
            "sources": ["cbr"],
            "notifications_enabled": False,
        }
    finally:
        repo2.close()


def test_notifications_creation_dedup_read_and_404() -> None:
    repo = MonitoringRepository("sqlite:///:memory:")
    repo.init_db()
    client = TestClient(create_monitoring_app(repository=repo))

    try:
        relevant_result = SimpleNamespace(
            publication_id="cbr-na-6900",
            revision=1,
            title="Указание № 6900-У об отчётности",
            source="Банк России",
            source_url="https://www.cbr.ru/na/6900",
            published_on=date(2026, 12, 17),
            processing_status="completed",
            decision="relevant",
            topic="Отчётность",
            summary="Добавлено новое поле «Вид операции».",
            reason="Затронут пункт 4.2 регламента.",
            regulation_version="training-v1",
        )
        irrelevant_result = SimpleNamespace(
            publication_id="cbr-na-6901",
            revision=1,
            title="Посторонняя новость",
            source="Банк России",
            source_url="https://www.cbr.ru/na/6901",
            processing_status="completed",
            decision="irrelevant",
            topic="Прочее",
            reason="Не относится к профилю компании",
            summary=None,
        )
        review_result = SimpleNamespace(
            publication_id="pravo-0001202612170011",
            revision=1,
            title="Скан-копия постановления",
            source="Официальное опубликование правовых актов",
            source_url="http://publication.pravo.gov.ru/document/0001202612170011",
            processing_status="completed",
            decision="needs_review",
            reason="PDF не содержит текстового слоя",
            summary=None,
        )

        # Релевантный и спорный создают уведомления, посторонний — нет
        n1 = repo.create_notification_for_analysis(relevant_result)
        n1_dup = repo.create_notification_for_analysis(relevant_result)
        n_irr = repo.create_notification_for_analysis(irrelevant_result)
        n2 = repo.create_notification_for_analysis(review_result)

        assert n1 is not None and n1_dup is not None
        assert n1.id == n1_dup.id  # Без дублей на то же событие
        assert n_irr is None
        assert n2 is not None

        # При выключенных уведомлениях новые не создаются
        repo.update_settings(ServiceSettingsPatch(notifications_enabled=False))
        n_disabled = repo.create_notification(
            publication_id="cbr-na-9999",
            revision=1,
            title="Отключённое уведомление",
            decision="relevant",
            reason="Проверка флага",
        )
        assert n_disabled is None

        # GET /notifications возвращает оба созданных уведомления
        resp_list = client.get("/notifications")
        assert resp_list.status_code == 200
        items = resp_list.json()
        assert len(items) == 2
        assert {item["decision"] for item in items} == {"relevant", "needs_review"}
        assert all(item["reason"] for item in items)
        assert all(item["read"] is False for item in items)

        # PATCH /notifications/{id}/read — идемпотентно помечает прочитанным
        resp_read1 = client.patch(f"/notifications/{n1.id}/read")
        assert resp_read1.status_code == 200
        assert resp_read1.json()["read"] is True

        resp_read2 = client.patch(f"/notifications/{n1.id}/read")
        assert resp_read2.status_code == 200
        assert resp_read2.json()["id"] == n1.id
        assert resp_read2.json()["read"] is True

        # Несуществующее уведомление -> 404 в формате ErrorEnvelope
        resp_404 = client.patch("/notifications/999999/read")
        assert resp_404.status_code == 404
        assert resp_404.json()["error"]["code"] == "NOTIFICATION_NOT_FOUND"
    finally:
        repo.close()


def test_scheduler_error_isolation_lock_protection_and_reschedule(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'scheduler.db').as_posix()}"
    pub_repo = PublicationRepository(db_url)
    pub_repo.init_db()
    mon_repo = MonitoringRepository(engine=pub_repo.engine)
    mon_repo.init_db()
    artifacts = FileArtifactStore(tmp_path / "raw")

    section_url = "https://www.cbr.ru/analytics/na_vr/"
    listing_html = """
    <html><body>
      <div class="item">
        <a href="/na/8800">Указание № 8800-У</a>
        <span>Официально опубликовано: 17.12.2026</span>
      </div>
    </body></html>
    """
    doc_html = "<html><body><main><h1>Указание № 8800-У</h1><p>Новые требования к отчётности.</p></main></body></html>"

    gate_started = threading.Event()
    gate_release = threading.Event()
    slow_mode = {"enabled": False}

    def cbr_handler(request: httpx.Request) -> httpx.Response:
        if slow_mode["enabled"]:
            gate_started.set()
            gate_release.wait(timeout=5.0)
        url = canonicalize_url(str(request.url))
        if url == canonicalize_url(section_url):
            return httpx.Response(200, text=listing_html, headers={"content-type": "text/html"})
        if url == "https://www.cbr.ru/na/8800":
            return httpx.Response(200, text=doc_html, headers={"content-type": "text/html"})
        return httpx.Response(404)

    class FailingPravoAdapter:
        source_code = "pravo"
        source_name = "Официальное опубликование правовых актов"

        def discover_links(self, **_kwargs: object) -> list[object]:
            raise SourceFetchError("pravo.gov.ru временно недоступен (503)")

        def fetch_publication(self, *_args: object, **_kwargs: object) -> object:
            raise SourceFetchError("unreachable")

    saved_callbacks: list[str] = []

    def on_saved(pub: object, _rev: object) -> None:
        saved_callbacks.append(getattr(pub, "external_id", ""))

    scheduler = RadarScheduler(
        publication_repository=pub_repo,
        monitoring_repository=mon_repo,
        adapter_factories={
            "cbr": lambda: CbrAdapter(
                section_url=section_url,
                http_client=httpx.Client(transport=httpx.MockTransport(cbr_handler)),
            ),
            "pravo": FailingPravoAdapter,
        },
        artifact_store=artifacts,
        lock_dir=tmp_path / "locks",
        on_revision_saved=on_saved,
    )

    try:
        # 1. Изоляция сбоев: pravo падает, но cbr успешно завершается и запускает callback
        results = scheduler.run_active_sources_once(since=date(2026, 12, 17), until=date(2026, 12, 17))
        by_src = {res.source: res for res in results}
        assert by_src["cbr"].run is not None and by_src["cbr"].run.status == "completed"
        assert by_src["pravo"].run is not None and by_src["pravo"].run.status == "failed"
        assert saved_callbacks == ["cbr-na-8800"]

        # Проверяем совместимость со схемой Кости PublicationInput
        record = pub_repo.get_by_external_id("cbr", "cbr-na-8800")
        assert record is not None
        as_input = publication_to_analysis_input_dict(record)
        assert as_input["publication_id"] == "cbr-na-8800"
        assert as_input["revision"] == 1
        assert as_input["source"] == "Банк России"
        assert as_input["source_url"] == "https://www.cbr.ru/na/8800"
        assert as_input["published_on"] == "2026-12-17"
        assert as_input["extraction_status"] == "ok"
        assert as_input["content_hash"]
        assert "Новые требования к отчётности" in as_input["text"]

        # Статусы источников отражают успех cbr и ошибку pravo
        statuses = {s.source: s for s in mon_repo.get_sources_status()}
        assert statuses["cbr"].last_success is not None
        assert statuses["cbr"].documents_found == 1
        assert statuses["cbr"].error is None
        assert statuses["pravo"].last_success is None
        assert "503" in (statuses["pravo"].error or "")

        # 2. Защита от одновременного повторного запуска того же источника
        slow_mode["enabled"] = True
        worker = threading.Thread(target=scheduler.run_source_once, args=("cbr",))
        worker.start()
        assert gate_started.wait(timeout=3.0)
        concurrent = scheduler.run_source_once("cbr")
        assert concurrent.skipped_due_to_lock is True
        gate_release.set()
        worker.join(timeout=5.0)
        slow_mode["enabled"] = False

        # 3. Старт APScheduler, динамическая смена интервала и корректная остановка
        scheduler.start(run_immediately=False)
        assert scheduler.is_running is True
        updated = mon_repo.update_settings(ServiceSettingsPatch(interval_seconds=120, timezone="UTC"))
        scheduler.sync_schedule(updated)
        time.sleep(0.05)
        scheduler.stop(wait=True)
        assert scheduler.is_running is False
    finally:
        scheduler.stop(wait=True)
        pub_repo.close()
