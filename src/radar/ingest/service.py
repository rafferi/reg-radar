"""Сервис оркестрации сбора публикаций и записи редакций в БД (Issue #3)."""

from __future__ import annotations

from datetime import UTC, date, datetime

from radar.ingest.base import SourceAdapter, SourceFetchError
from radar.ingest.schemas import (
    FetchedPublication,
    IngestItemResult,
    IngestRunReport,
    PublicationRecord,
)
from radar.ingest.storage import FileArtifactStore, PublicationRepository


class IngestService:
    """Координирует обход источника адаптером, сохранение оригиналов и версионирование в БД."""

    def __init__(
        self,
        *,
        adapter: SourceAdapter,
        repository: PublicationRepository,
        artifact_store: FileArtifactStore | None = None,
    ) -> None:
        self._adapter = adapter
        self._repository = repository
        self._artifact_store = artifact_store

    def ingest_fetched(
        self,
        fetched: FetchedPublication,
    ) -> tuple[IngestItemResult, PublicationRecord]:
        """Сохранить уже полученный адаптером документ в БД и хранилище оригиналов."""
        return self._repository.save_fetched_publication(
            fetched,
            artifact_store=self._artifact_store,
        )

    def ingest_url(
        self,
        url: str,
        *,
        external_id: str | None = None,
        title: str | None = None,
        published_on: date | None = None,
    ) -> tuple[IngestItemResult, PublicationRecord]:
        """Загрузить одну публикацию по URL через адаптер и записать её редакцию в БД.

        При сетевом или HTTP-сбое фиксирует ошибку попытки в таблице `ingest_attempts`
        отдельно от истории редакций и пробрасывает `SourceFetchError`.
        """
        fetched = self._fetch(url, external_id=external_id, title=title, published_on=published_on)
        return self.ingest_fetched(fetched)

    def _fetch(
        self, url: str, *, external_id: str | None, title: str | None, published_on: date | None,
    ) -> FetchedPublication:
        try:
            return self._adapter.fetch_publication(
                url,
                external_id=external_id,
                title=title,
                published_on=published_on,
            )
        except SourceFetchError as exc:
            self._repository.record_failed_attempt(
                source=self._adapter.source_code,
                canonical_url=url,
                external_id=external_id,
                error_message=str(exc),
            )
            raise

    def run_section(
        self,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int | None = None,
    ) -> IngestRunReport:
        """Обойти раздел источника и сохранить все найденные публикации.

        При частичном сбое на конкретном документе ошибка фиксируется в отчёте,
        а обход остальных документов продолжается.
        """
        started_at = datetime.now(UTC)
        # Some listings have no date. Apply the limit after checking the
        # actual publication, before inserting anything or calling the LLM.
        dated = since is not None or until is not None
        links = self._adapter.discover_links(since=since, until=until, limit=None if dated else limit)

        results: list[IngestItemResult] = []
        created_count = 0
        new_revision_count = 0
        unchanged_count = 0
        error_count = 0

        for link in links:
            if limit is not None and len(results) >= limit:
                break
            try:
                fetched = self._fetch(
                    link.url,
                    external_id=link.external_id,
                    title=link.title,
                    published_on=link.published_on,
                )
                if dated and (
                    fetched.published_on is None
                    or (since is not None and fetched.published_on < since)
                    or (until is not None and fetched.published_on > until)
                ):
                    continue
                item_result, _ = self.ingest_fetched(fetched)
            except SourceFetchError as exc:
                # Ошибка попытки уже зафиксирована в _fetch
                error_count += 1
                results.append(
                    IngestItemResult(
                        source=self._adapter.source_code,
                        external_id=link.external_id,
                        canonical_url=link.url,
                        outcome="error",
                        error=str(exc),
                    )
                )
                continue
            except (ValueError, RuntimeError) as exc:
                self._repository.record_failed_attempt(
                    source=self._adapter.source_code,
                    canonical_url=link.url,
                    external_id=link.external_id,
                    error_message=str(exc),
                )
                error_count += 1
                results.append(
                    IngestItemResult(
                        source=self._adapter.source_code,
                        external_id=link.external_id,
                        canonical_url=link.url,
                        outcome="error",
                        error=str(exc),
                    )
                )
                continue

            results.append(item_result)
            if item_result.outcome == "created":
                created_count += 1
            elif item_result.outcome == "new_revision":
                new_revision_count += 1
            elif item_result.outcome == "unchanged":
                unchanged_count += 1

        finished_at = datetime.now(UTC)
        return IngestRunReport(
            source=self._adapter.source_code,
            started_at=started_at,
            finished_at=finished_at,
            total_seen=len(results),
            created_count=created_count,
            new_revision_count=new_revision_count,
            unchanged_count=unchanged_count,
            error_count=error_count,
            items=tuple(results),
        )
