from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack
from datetime import date
from pathlib import Path

from radar.analysis.graph import MODEL_ERRORS, AnalysisService, default_analysis_policy
from radar.analysis.prompts import DEFAULT_PROMPT_VERSION
from radar.analysis.publication import publication_response
from radar.analysis.schemas import AnalysisResult, CompanyProfile, PublicationInput
from radar.core.config import Settings
from radar.ingest.cbr import DEFAULT_CBR_SECTION_URL, CbrAdapter
from radar.ingest.pravo import DEFAULT_PRAVO_LIST_URL, PravoAdapter
from radar.ingest.schemas import PublicationRecord, RevisionRecord
from radar.ingest.storage import FileArtifactStore, PublicationRepository
from radar.monitoring.scheduler import RadarScheduler
from radar.monitoring.storage import MonitoringRepository
from radar.product.gigachat import create_llm
from radar.product.profiles import ProfileRepository, ProfileSnapshot
from radar.product.storage import ProductRepository
from radar.regulation.embeddings import LocalOnnxEmbedder
from radar.regulation.schemas import RegulationVersion
from radar.regulation.store import RegulationStore

logger = logging.getLogger(__name__)


def regulation_response(version: RegulationVersion) -> dict:
    return {
        "name": version.name, "version": version.version, "status": version.status,
        "is_active": version.is_active, "clause_count": len(version.clauses),
        "created_at": version.created_at.isoformat(),
        "error_message": "Не удалось построить индекс" if version.error_message else None,
        "clauses": [c.model_dump(mode="json") for c in version.clauses],
    }


class ProductService:
    def __init__(self, *, publications: PublicationRepository, monitoring: MonitoringRepository,
                 regulations: RegulationStore, analyzer: AnalysisService | None,
                 profile: CompanyProfile, collect: Callable, model_name: str,
                 retry_seconds: float = 300, prompt_version: str = DEFAULT_PROMPT_VERSION):
        self.publications = publications
        self.monitoring = monitoring
        self.regulations = regulations
        self.analyzer = analyzer
        self.profiles = ProfileRepository(publications.engine)
        self.profile_lock = threading.RLock()
        self.profile_snapshot = self.profiles.get() or self.profiles.save(profile)
        self.collect = collect
        self.model_name = model_name
        self.prompt_version = prompt_version
        self._fallback_policy = default_analysis_policy(prompt_version) if analyzer is None else None
        self.retry_seconds = retry_seconds
        self.repo = ProductRepository(publications.engine)
        self.resources = ExitStack()
        self.analysis_lock = threading.Lock()
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.job_lock = threading.Lock()
        self.thread: threading.Thread | None = None

    @property
    def profile(self) -> CompanyProfile:
        return self.profile_snapshot.profile

    def update_profile(self, profile: CompanyProfile, expected: str) -> ProfileSnapshot:
        with self.profile_lock:
            snapshot = self.profiles.save(profile, expected_version=expected)
            self.profile_snapshot = snapshot
            self.wake.set()
            return snapshot

    def config_key(self, version: RegulationVersion, snapshot: CompanyProfile | None = None) -> str:
        prompt = self.analyzer.prompt_version if self.analyzer else self.prompt_version
        # Keep the original v1 key for existing profiles without work_areas.
        snapshot = snapshot or self.profile
        profile = snapshot.model_dump_json(
            exclude={"work_areas"} if not snapshot.work_areas else None
        )
        raw = "|".join((profile, version.version, version.content_hash,
                        version.embedding_model, self.model_name, prompt))
        if prompt != DEFAULT_PROMPT_VERSION:
            policy = self.analyzer.policy if self.analyzer else self._fallback_policy
            assert policy is not None
            raw += "|" + policy.model_dump_json()
        return hashlib.sha256(raw.encode()).hexdigest()

    @staticmethod
    def input_for(pub: PublicationRecord, rev: RevisionRecord) -> PublicationInput:
        return PublicationInput(publication_id=str(pub.id), revision=rev.revision,
                                title=rev.title, source=pub.source_name, source_url=pub.canonical_url,
                                published_on=rev.published_on, text=rev.extracted_text,
                                extraction_status=rev.extraction_status,
                                extraction_error=("Не удалось полностью извлечь текст"
                                                  if rev.extraction_status == "needs_review" else None),
                                content_hash=rev.content_hash)

    def base_result(self, pub: PublicationRecord, rev: RevisionRecord, **kwargs) -> AnalysisResult:
        return AnalysisResult(publication_id=str(pub.id), revision=rev.revision, title=rev.title,
                              source=pub.source_name, source_url=pub.canonical_url,
                              published_on=rev.published_on,
                              prompt_version=self.analyzer.prompt_version if self.analyzer else self.prompt_version,
                              **kwargs)

    def process_pending(self, *, limit: int = 5) -> int:
        with self.analysis_lock:
            return self._process_pending(limit)

    def _process_pending(self, limit: int) -> int:
        # Chroma and GigaChat belong exclusively to this single API worker.
        version = self.regulations.get_active_version()
        if version is None:
            return 0
        profile = self.profile
        key = self.config_key(version, profile)
        count = 0
        for pub in self.publications.list_publications():
            for rev in pub.revisions:
                if self.profile != profile:
                    return count
                if rev != pub.latest_revision:
                    historical = self.repo.get(rev.id)
                    if historical and historical[0].processing_status == "completed":
                        continue
                previous = self.repo.get(rev.id, config_key=key)
                if previous:
                    last, updated = previous
                    if last.processing_status == "completed":
                        continue
                    if last.processing_status == "failed" and (
                        last.error_message == MODEL_ERRORS["FILTERED"] or time.time() - updated < self.retry_seconds
                    ):
                        continue
                if rev.extraction_status == "needs_review" or not rev.extracted_text.strip():
                    result = self.base_result(pub, rev, processing_status="completed", decision="needs_review",
                                              regulation_version=version.version,
                                              reason="Текст недоступен или извлечён не полностью. Проверьте оригинал.")
                elif self.analyzer is None:
                    result = self.base_result(pub, rev, processing_status="failed",
                                              regulation_version=version.version,
                                              error_message="Не настроены учётные данные GigaChat")
                elif self.analyzer.retry_after:
                    # Keep unprocessed documents pending while the provider is throttling us.
                    continue
                else:
                    try:
                        result = self.analyzer.analyze(self.input_for(pub, rev), profile=profile,
                                                       regulation_version=version.version)
                        # Cache tracks the requested configuration even when classification
                        # ends before RAG. Never attach matches from another version.
                        if result.regulation_version not in (None, version.version):
                            raise ValueError("Несовпадение версии анализа")
                        result = result.model_copy(update={"regulation_version": version.version})
                        if result.processing_status == "failed" and result.error_message not in MODEL_ERRORS.values():
                            result = result.model_copy(update={"error_message": "Сбой анализа"})
                    except Exception:
                        logger.error("Analysis failed for publication %s revision %s", pub.id, rev.revision)
                        result = self.base_result(pub, rev, processing_status="failed",
                                                  regulation_version=version.version, error_message="Сбой анализа")
                self.repo.save(rev.id, key, version, result,
                               notify=self.monitoring.get_settings().notifications_enabled)
                count += 1
                if count >= limit or self.stop.is_set():
                    return count
        return count

    def card(self, pub: PublicationRecord, rev: RevisionRecord,
             *, version: str | None = None) -> dict | None:
        active = self.regulations.get_active_version()
        if version is not None and (not active or version != active.version or pub.latest_revision != rev):
            stored = self.repo.get(rev.id, version=version)
            if stored is None:
                return None
        else:
            stored = self.repo.get(rev.id, config_key=self.config_key(active)) if active else None
            # Preserve previous analyses when a user opens an older revision.
            if stored is None and pub.latest_revision != rev:
                stored = self.repo.get(rev.id)
        result = stored[0] if stored else self.base_result(pub, rev, processing_status="pending",
                         reason="Ожидает анализа" if self.regulations.get_active_version() else "Загрузите регламент")
        result = result.model_copy(update={"published_on": rev.published_on})
        return publication_response(result, source=pub.source, source_name=pub.source_name)

    def feed(self, *, start: date | None = None, end: date | None = None,
             source: str | None = None, decision: str | None = None) -> list[dict]:
        cards = []
        for pub in self.publications.list_publications(source=source):
            rev = pub.latest_revision
            if not rev or (start and (rev.published_on is None or rev.published_on < start)) or (
                end and (rev.published_on is None or rev.published_on > end)):
                continue
            card = self.card(pub, rev)
            if card is not None and (decision is None or card["decision"] == decision):
                cards.append(card)
        return sorted(cards, key=lambda c: (c["published_on"] or "", int(c["id"])), reverse=True)

    def enqueue(self) -> dict:
        with self.job_lock:
            job = self.repo.enqueue()
        self.wake.set()
        return job

    def run_job_once(self) -> bool:
        job_id = self.repo.claim()
        if not job_id:
            return False
        error = None
        try:
            results = self.collect()
            if not results:
                error = "Нет активных источников"
            elif any(r.error or r.skipped_due_to_lock or (r.report and r.report.error_count) for r in results):
                error = "Один или несколько источников недоступны, проверяются другим процессом или обработаны частично"
        except Exception:
            logger.error("Manual collection failed")
            error = "Не удалось выполнить сбор"
        self.repo.finish(job_id, error)
        return True

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                self.run_job_once()
                self.process_pending()
            except Exception:
                logger.error("Product worker iteration failed")
            self.wake.wait(5)
            self.wake.clear()

    def start_worker(self) -> None:
        self.repo.recover_jobs()
        self.stop.clear()
        self.thread = threading.Thread(target=self.run, name="product-worker", daemon=True)
        self.thread.start()

    def stop_worker(self) -> None:
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join()
        self.resources.close()


def build_service(settings: Settings) -> ProductService:
    pub = PublicationRepository(settings.database_url.get_secret_value())
    pub.init_db()
    mon = MonitoringRepository(engine=pub.engine)
    mon.init_db()
    data = settings.radar_data_dir
    store = RegulationStore(
        embedder=LocalOnnxEmbedder(repo_id=settings.radar_onnx_model,
                                  revision=settings.radar_onnx_revision,
                                  cache_dir=settings.radar_models_dir or data / "models"),
        persist_dir=data / "regulations",
    )
    saved = ProfileRepository(pub.engine).get()
    profile = saved.profile if saved else CompanyProfile.model_validate_json(
        settings.radar_company_profile.read_text(encoding="utf-8-sig")
    )
    ca_bundle = settings.cbr_ca_bundle or True
    scheduler = RadarScheduler(
        publication_repository=pub, monitoring_repository=mon,
        adapter_factories={
            "cbr": lambda: CbrAdapter(section_url=os.getenv("CBR_SECTION_URL", DEFAULT_CBR_SECTION_URL),
                                     timeout_seconds=settings.parser_timeout, ca_bundle=ca_bundle),
            "pravo": lambda: PravoAdapter(section_url=os.getenv("PRAVO_LIST_URL", DEFAULT_PRAVO_LIST_URL),
                                         timeout_seconds=settings.parser_timeout, ca_bundle=ca_bundle),
        },
        artifact_store=FileArtifactStore(settings.radar_raw_dir or data / "raw"),
        lock_dir=Path(os.getenv("RADAR_LOCK_DIR", str(data / "locks"))),
        limit_per_source=None,
    )
    service = ProductService(publications=pub, monitoring=mon, regulations=store, analyzer=None,
                          profile=profile, collect=scheduler.run_active_sources_once,
                          model_name=settings.gigachat_model, prompt_version=settings.radar_analysis_prompt)
    if settings.credentials:
        with ExitStack() as resources:
            service.analyzer = AnalysisService(
                regulation_store=store, prompt_version=settings.radar_analysis_prompt,
                llm=create_llm(resources, settings),
            )
            service.resources = resources.pop_all()
    return service
