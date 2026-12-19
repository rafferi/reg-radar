from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    select,
    update,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Mapped, mapped_column, sessionmaker

from radar.analysis.schemas import AnalysisResult
from radar.analysis.validator import quote_exists_in_source
from radar.ingest.storage import Base, RevisionORM
from radar.monitoring.storage import NotificationORM
from radar.regulation.schemas import RegulationVersion


class SavedAnalysis(Base):
    __tablename__ = "product_analyses"
    __table_args__ = (UniqueConstraint("revision_id", "config_key", name="uq_analysis_revision_config"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision_id: Mapped[int] = mapped_column(ForeignKey("publication_revisions.id"), index=True)
    version: Mapped[str] = mapped_column(String(255))
    config_key: Mapped[str] = mapped_column(String(64))
    payload: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[float] = mapped_column(Float)


class AnalysisAttempt(Base):
    __tablename__ = "product_analysis_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("product_analyses.id"), index=True)
    status: Mapped[str] = mapped_column(String(20))
    finished_at: Mapped[float] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)


class CollectionJob(Base):
    __tablename__ = "product_collection_jobs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[float] = mapped_column(Float)


def job_dict(row: CollectionJob) -> dict:
    return {"job_id": row.id, "status": row.status, "error": row.error}


class ProductRepository:
    def __init__(self, engine: Engine):
        self.sessions = sessionmaker(bind=engine, expire_on_commit=False)
        Base.metadata.create_all(engine)

    def get(self, revision_id: int, *, config_key: str | None = None,
            version: str | None = None) -> tuple[AnalysisResult, float] | None:
        with self.sessions() as session:
            query = select(SavedAnalysis).where(SavedAnalysis.revision_id == revision_id)
            if config_key is not None:
                query = query.where(SavedAnalysis.config_key == config_key)
            if version is not None:
                query = query.where(SavedAnalysis.version == version)
            row = session.scalars(query.order_by(SavedAnalysis.updated_at.desc(), SavedAnalysis.id.desc())).first()
            return (AnalysisResult.model_validate_json(row.payload), row.updated_at) if row else None

    def history(self, revision_id: int, key: str) -> list[dict]:
        with self.sessions() as session:
            rows = session.scalars(select(AnalysisAttempt).join(SavedAnalysis).where(
                SavedAnalysis.revision_id == revision_id, SavedAnalysis.config_key == key
            ).order_by(AnalysisAttempt.id))
            return [{"status": r.status, "finished_at": datetime.fromtimestamp(r.finished_at, UTC),
                     "error": r.error} for r in rows]

    def queue_retry(self, revision_id: int, key: str) -> bool:
        with self.sessions.begin() as session:
            row = session.scalar(select(SavedAnalysis).where(
                SavedAnalysis.revision_id == revision_id, SavedAnalysis.config_key == key
            ))
            if not row:
                return False
            result = AnalysisResult.model_validate_json(row.payload)
            if result.processing_status != "failed":
                return False
            pending = result.model_copy(update={"processing_status": "pending", "error_message": None})
            changed = session.execute(update(SavedAnalysis).where(
                SavedAnalysis.id == row.id, SavedAnalysis.payload == row.payload,
                SavedAnalysis.updated_at == row.updated_at
            ).values(payload=pending.model_dump_json()))
            return changed.rowcount == 1

    def save(self, revision_id: int, config_key: str, snapshot: RegulationVersion,
             result: AnalysisResult, *, notify: bool) -> None:
        version = snapshot.version
        with self.sessions.begin() as session:
            rev = session.get(RevisionORM, revision_id)
            if (not rev or result.publication_id != str(rev.publication_id)
                    or result.revision != rev.revision or result.regulation_version != version):
                raise ValueError("Analysis does not match its revision or regulation")
            rules = {c.clause_id: c for c in snapshot.clauses}
            for match in result.matches:
                clause = rules.get(match.clause_id)
                if (not clause or match.process != clause.process
                        or not quote_exists_in_source(match.publication_quote, rev.extracted_text)
                        or not quote_exists_in_source(match.clause_quote, clause.text)):
                    result = result.model_copy(update={
                        "decision": "needs_review", "matches": (), "summary": None,
                        "reason": "При сохранении не удалось подтвердить пункт или цитату. Проверьте оригинал.",
                    })
                    break
            row = session.scalars(select(SavedAnalysis).where(
                SavedAnalysis.revision_id == revision_id,
                SavedAnalysis.config_key == config_key,
            )).first()
            if row is None:
                row = SavedAnalysis(revision_id=revision_id, config_key=config_key, version=version)
                session.add(row)
            row.payload = result.model_dump_json()
            row.updated_at = datetime.now(UTC).timestamp()
            session.flush()
            session.add(AnalysisAttempt(analysis_id=row.id, status=result.processing_status,
                                        finished_at=row.updated_at, error=result.error_message))
            if notify and result.processing_status == "completed" and result.decision in ("relevant", "needs_review"):
                existing = session.scalars(select(NotificationORM).where(
                    NotificationORM.publication_id == result.publication_id,
                    NotificationORM.revision == result.revision,
                    NotificationORM.decision == result.decision,
                )).first()
                if existing is None:
                    session.add(NotificationORM(
                        publication_id=result.publication_id, revision=result.revision,
                        title=result.title, decision=result.decision,
                        reason=result.reason or result.summary or "Требуется внимание специалиста",
                        created_at=datetime.now(UTC), read=False,
                    ))

    def recover_jobs(self) -> None:
        with self.sessions.begin() as session:
            session.execute(update(CollectionJob).where(CollectionJob.status == "running")
                            .values(status="failed", error="Сбор прерван перезапуском API"))

    def enqueue(self) -> dict:
        with self.sessions.begin() as session:
            active = session.scalars(select(CollectionJob).where(
                CollectionJob.status.in_(("pending", "running"))
            ).order_by(CollectionJob.created_at)).first()
            if active is not None:
                return job_dict(active)
            row = CollectionJob(id=uuid4().hex, status="pending", error=None,
                                created_at=datetime.now(UTC).timestamp())
            session.add(row)
            return job_dict(row)

    def job(self, job_id: str) -> dict | None:
        with self.sessions() as session:
            row = session.get(CollectionJob, job_id)
            return job_dict(row) if row else None

    def claim(self) -> str | None:
        with self.sessions.begin() as session:
            row = session.scalars(select(CollectionJob).where(CollectionJob.status == "pending")
                                  .order_by(CollectionJob.created_at)).first()
            if row is None:
                return None
            result = session.execute(update(CollectionJob).where(
                CollectionJob.id == row.id, CollectionJob.status == "pending"
            ).values(status="running"))
            return row.id if result.rowcount == 1 else None

    def finish(self, job_id: str, error: str | None) -> None:
        with self.sessions.begin() as session:
            row = session.get(CollectionJob, job_id)
            if row:
                row.status = "failed" if error else "completed"
                row.error = error
