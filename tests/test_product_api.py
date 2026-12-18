"""HTTP integration with real SQLite and Chroma; external LLM/source are test doubles."""
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
import yaml
from jsonschema import Draft202012Validator

from radar.analysis.graph import AnalysisService
from radar.analysis.schemas import ClassificationDraft, ClauseMatch, CompanyProfile, MappingDraft
from radar.ingest.schemas import FetchedPublication
from radar.ingest.storage import PublicationRepository
from radar.monitoring.storage import MonitoringRepository
from radar.product.api import create_app
from radar.product.service import ProductService
from radar.regulation.embeddings import LocalHashEmbedder
from radar.regulation.store import RegulationStore

ROOT = Path(__file__).resolve().parents[1]
MARKDOWN = "# Учебный регламент\n\n## 4.2 Отчётность\nБухгалтер готовит выгрузку.\n"
QUOTE = "В форму добавляется новое поле."
PROFILE = CompanyProfile(name="Учебная компания", description="Финансовая отчётность",
                         focus_areas=("Отчётность",))


class FakeLLM:
    model_name = "test-llm"
    calls = 0

    def classify(self, **_kwargs):
        self.calls += 1
        return ClassificationDraft(decision="relevant", confidence=0.99, topic="Отчётность",
                                   reason="Изменена форма", search_queries=("Отчётность",))

    def map_clauses(self, **_kwargs):
        return MappingDraft(decision="relevant", summary="В форме новое поле", matches=(
            ClauseMatch(clause_id="4.2", process="Отчётность", publication_quote=QUOTE,
                        clause_quote="Бухгалтер готовит выгрузку.", action="Обновить выгрузку"),
        ))


def add_publication(repo, *, hash_value="abc", extraction="ok", source="cbr"):
    _, pub = repo.save_fetched_publication(FetchedPublication(
        source=source, source_name="Банк России", external_id="training-one",
        canonical_url="https://example.org/training-one", title="Учебная публикация",
        published_on=date(2026, 12, 17), extracted_text=QUOTE,
        content_hash=hash_value, extraction_status=extraction,
    ))
    return pub


@pytest.fixture
def fixture(tmp_path):
    pubs = PublicationRepository(f"sqlite:///{(tmp_path / 'radar.db').as_posix()}")
    pubs.init_db()
    monitor = MonitoringRepository(engine=pubs.engine)
    monitor.init_db()
    store = RegulationStore.in_memory(embedder=LocalHashEmbedder())
    llm = FakeLLM()
    analyzer = AnalysisService(regulation_store=store, llm=llm)
    def collect():
        add_publication(pubs)
        return [SimpleNamespace(error=None, skipped_due_to_lock=False, report=None)]
    service = ProductService(publications=pubs, monitoring=monitor, regulations=store,
                             analyzer=analyzer, profile=PROFILE, collect=collect, model_name=llm.model_name)
    with TestClient(create_app(service, start_worker=False)) as client:
        yield service, client, llm
    pubs.close()


def upload(client, version="v1", markdown=MARKDOWN):
    return client.post("/regulations", data={"name": "Учебный регламент", "version": version},
                       files={"file": ("regulation.md", markdown.encode(), "text/markdown")})


def test_end_to_end_contract(fixture):
    service, client, llm = fixture
    assert client.get("/health").status_code == 200
    assert client.get("/settings").status_code == 200
    assert client.get("/publications").json() == []
    response = upload(client)
    assert response.status_code == 201, response.text
    assert response.json()["is_active"] and response.json()["clause_count"] == 1
    assert client.get("/regulations/v1").json()["clauses"][0]["clause_id"] == "4.2"
    assert upload(client).status_code == 409
    assert upload(client, "bad", "# no clauses").status_code == 400

    job = client.post("/publications/collect")
    assert job.status_code == 202
    job_id = job.json()["job_id"]
    assert client.post("/publications/collect").json()["job_id"] == job_id
    assert service.run_job_once()
    assert client.get("/jobs/" + job_id).json()["status"] == "completed"
    pending = client.get("/publications").json()[0]
    assert pending["processing_status"] == "pending" and pending["decision"] is None
    assert service.process_pending() == 1
    assert service.process_pending() == 0
    assert llm.calls == 1

    card = client.get("/publications").json()[0]
    assert card["decision"] == "relevant", card
    assert card["matches"][0]["publication_quote"] == QUOTE
    schema = yaml.safe_load((ROOT / "docs/api/openapi.yaml").read_text(encoding="utf-8"))
    validate = Draft202012Validator({"components": schema["components"], **schema["components"]["schemas"]["Publication"]})
    validate.validate(card)
    validate.validate(pending)
    pid = card["id"]
    assert client.get(f"/publications/{pid}?revision=1&regulation_version=v1").json() == card
    assert client.get("/publications?source=pravo").json() == []
    assert client.get("/publications?decision=irrelevant").json() == []
    assert client.get("/publications?from=2026-12-18").json() == []
    report = client.get("/reports?from=2026-12-17&to=2026-12-17")
    assert report.status_code == 200 and "text/markdown" in report.headers["content-type"]
    assert QUOTE in report.text and "Бухгалтер готовит выгрузку." in report.text
    notifications = client.get("/notifications").json()
    assert len(notifications) == 1 and notifications[0]["publication_id"] == pid
    assert client.patch("/notifications/" + notifications[0]["id"] + "/read").json()["read"]
    assert client.get("/publications/999").status_code == 404
    assert client.get("/reports?from=2026-12-18&to=2026-12-17").status_code == 400

    assert upload(client, "v2").status_code == 201
    assert service.process_pending() == 1
    assert client.get(f"/publications/{pid}").json()["regulation_version"] == "v2"
    assert client.get(f"/publications/{pid}?revision=1&regulation_version=v1").json() == card
    assert len(client.get("/notifications").json()) == 1
    assert client.get(f"/publications/{pid}?regulation_version=missing").status_code == 404
    add_publication(service.publications, hash_value="def")
    assert service.process_pending() == 1
    assert client.get(f"/publications/{pid}").json()["revision"] == 2
    assert client.get(f"/publications/{pid}?revision=1&regulation_version=v1").json() == card


def test_no_model_failure_and_manual_review(fixture):
    service, client, _ = fixture
    assert upload(client).status_code == 201
    service.analyzer = None
    pub = add_publication(service.publications)
    assert service.process_pending() == 1
    card = client.get(f"/publications/{pub.id}").json()
    assert card["processing_status"] == "failed" and card["decision"] is None
    assert card["matches"] == []
    assert client.get("/notifications").json() == []
    add_publication(service.publications, hash_value="unreadable", extraction="needs_review")
    assert service.process_pending() == 1
    assert client.get(f"/publications/{pub.id}").json()["decision"] == "needs_review"
    assert len(client.get("/notifications").json()) == 1


def test_collection_failure_and_restart(fixture):
    service, client, _ = fixture
    service.collect = lambda: [SimpleNamespace(error="timeout", skipped_due_to_lock=False, report=None)]
    job_id = client.post("/publications/collect").json()["job_id"]
    assert service.run_job_once()
    assert client.get("/jobs/" + job_id).json()["status"] == "failed"
    second = client.post("/publications/collect").json()["job_id"]
    assert second != job_id
    assert service.repo.claim() == second
    service.repo.recover_jobs()
    assert client.get("/jobs/" + second).json()["status"] == "failed"
