"""Один профиль компании. Каждая изменённая редакция хранится отдельно."""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import JSON, DateTime, Engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from radar.analysis.schemas import CompanyProfile
from radar.ingest.storage import Base


class ProfileORM(Base):
    __tablename__ = "product_company_profiles"

    revision: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ProfileSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)
    version: str
    profile: CompanyProfile


class ProfileConflict(Exception):
    """Клиент редактировал устаревшую версию."""


def _snapshot(row: ProfileORM) -> ProfileSnapshot:
    return ProfileSnapshot(version=str(row.revision), profile=CompanyProfile.model_validate(row.data))


class ProfileRepository:
    def __init__(self, engine: Engine):
        self._engine = engine
        ProfileORM.__table__.create(engine, checkfirst=True)

    def get(self, version: str | None = None) -> ProfileSnapshot | None:
        """Без номера возвращает актуальную версию, с номером — точный снимок для анализа."""
        with Session(self._engine) as session:
            if version is None:
                row = session.scalar(select(ProfileORM).order_by(ProfileORM.revision.desc()).limit(1))
            elif version.isascii() and version.isdecimal() and len(version) <= 10:
                row = session.get(ProfileORM, int(version))
                if row and str(row.revision) != version:
                    return None
            else:
                return None
            return _snapshot(row) if row else None

    def save(self, profile: CompanyProfile, *, expected_version: str | None = None) -> ProfileSnapshot:
        current = self.get()
        if current and current.profile == profile:
            return current
        if (current.version if current else None) != expected_version:
            raise ProfileConflict
        # Первичный ключ не даст двум одновременным записям заменить друг друга.
        row = ProfileORM(
            revision=int(current.version) + 1 if current else 1,
            data=profile.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
        try:
            with Session(self._engine, expire_on_commit=False) as session, session.begin():
                session.add(row)
        except IntegrityError:
            latest = self.get()
            if latest and latest.profile == profile:
                return latest
            if latest and latest != current:
                raise ProfileConflict from None
            raise
        return _snapshot(row)


class ProfileUpdate(CompanyProfile):
    model_config = ConfigDict(extra="forbid")
    work_areas: tuple[str, ...] = Field(min_length=1, description="Направления работы компании")
    version: str | None = Field(default=None, description="Версия, полученная при чтении профиля")

    @field_validator("work_areas")
    @classmethod
    def _require_work_areas(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("Укажите хотя бы одно направление работы.")
        return value


class ProfileResponse(CompanyProfile):
    version: str

    @classmethod
    def from_snapshot(cls, snapshot: ProfileSnapshot) -> "ProfileResponse":
        return cls(version=snapshot.version, **snapshot.profile.model_dump())
