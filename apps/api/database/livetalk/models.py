"""SQLAlchemy mappings for the LiveTalk ``digital_human`` and ``taskmanager`` tables."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    pass


class DjangoDateTime(TypeDecorator[datetime]):
    """Django stores UTC timestamps without an offset in SQLite."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is not None and value.utcoffset() is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        return value.replace(tzinfo=timezone.utc) if value is not None else None


class DjangoJSON(JSON):
    """Keep SQLite text affinity, including when a JSON value is a number."""


@compiles(DjangoJSON, "sqlite")
def _compile_django_json(type_: DjangoJSON, compiler: Any, **kw: Any) -> str:
    return "TEXT"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _foreign_key(target: str) -> ForeignKey:
    # Django's SQLite backend creates deferred constraints for ForeignKey fields.
    return ForeignKey(target, deferrable=True, initially="DEFERRED")


class _Timestamps:
    created_time: Mapped[datetime] = mapped_column(DjangoDateTime(), default=_now)
    update_time: Mapped[datetime] = mapped_column(DjangoDateTime(), default=_now, onupdate=_now)


class User(Base):
    """Django user row referenced by the LiveTalk owner foreign keys."""

    __tablename__ = "auth_user"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(150), unique=True)
    password: Mapped[str] = mapped_column(String(128), deferred=True)
    first_name: Mapped[str] = mapped_column(String(150), default="")
    last_name: Mapped[str] = mapped_column(String(150), default="")
    email: Mapped[str] = mapped_column(String(254), default="")
    last_login: Mapped[datetime | None] = mapped_column(DjangoDateTime())
    date_joined: Mapped[datetime] = mapped_column(DjangoDateTime(), default=_now)
    is_superuser: Mapped[bool] = mapped_column(default=False)
    is_staff: Mapped[bool] = mapped_column(default=False)
    is_active: Mapped[bool] = mapped_column(default=True)


class _OwnedAsset(_Timestamps):
    id: Mapped[UUID] = mapped_column(Uuid(native_uuid=False), primary_key=True, default=uuid4)
    storage: Mapped[str] = mapped_column(String(50), default="default")
    owner_id: Mapped[int | None] = mapped_column(_foreign_key("auth_user.id"), index=True)

    @declared_attr
    def owner(cls) -> Mapped[User | None]:
        return relationship()


class _MediaRecord(_OwnedAsset):
    status: Mapped[int] = mapped_column(Integer, CheckConstraint("status >= 0"), default=1)


class _ProcessedMediaRecord(_MediaRecord):
    process_status: Mapped[str] = mapped_column(String(50), default="create")


class Avatar(_ProcessedMediaRecord, Base):
    __tablename__ = "digital_human_avatar"

    name: Mapped[str] = mapped_column(String(50), default="")
    model_name: Mapped[str] = mapped_column(String(255), default="")
    gender: Mapped[str] = mapped_column(String(50), default="")
    width: Mapped[int | None]
    height: Mapped[int | None]
    video_file: Mapped[str] = mapped_column(String(100), default="")

    frame_sequences: Mapped[list[FrameSequence]] = relationship(
        back_populates="avatar", cascade="all, delete"
    )

    def __str__(self) -> str:
        return f"{self.name} ({self.id})" if self.name else str(self.id)


class FrameSequence(_ProcessedMediaRecord, Base):
    __tablename__ = "digital_human_framesequence"

    avatar_id: Mapped[UUID] = mapped_column(_foreign_key("digital_human_avatar.id"), index=True)
    name: Mapped[str] = mapped_column(String(50), default="")
    model_name: Mapped[str] = mapped_column(String(255), default="")
    width: Mapped[int | None]
    height: Mapped[int | None]
    isstatic: Mapped[bool] = mapped_column(default=False)
    video_file: Mapped[str] = mapped_column(String(255), default="")
    video_gif: Mapped[str | None] = mapped_column(String(255))
    video_mp4: Mapped[str | None] = mapped_column(String(255))

    avatar: Mapped[Avatar] = relationship(back_populates="frame_sequences")


class Voice(_MediaRecord, Base):
    """One table for the Django Voice, Timbre, and Emotion models."""

    __tablename__ = "digital_human_voice"

    name: Mapped[str] = mapped_column(String(255), unique=True)
    source_type: Mapped[str] = mapped_column(String(10), default="system")
    material_type: Mapped[str] = mapped_column(String(20), default="timbre")
    description: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str | None] = mapped_column(Text)
    wav_file: Mapped[str | None] = mapped_column(String(100))

    def __str__(self) -> str:
        return self.name


class Audio(_ProcessedMediaRecord, Base):
    __tablename__ = "digital_human_audio"

    model_name: Mapped[str] = mapped_column(String(255), default="tts")
    message: Mapped[str | None] = mapped_column(Text)
    voice_id: Mapped[UUID | None] = mapped_column(
        _foreign_key("digital_human_voice.id"), index=True
    )
    emotion_id: Mapped[UUID | None] = mapped_column(
        _foreign_key("digital_human_voice.id"), index=True
    )
    emo_alpha: Mapped[float] = mapped_column(Float, default=1.0)
    duration_factor: Mapped[float] = mapped_column(Float, default=1.0)
    audio_file: Mapped[str | None] = mapped_column(String(100))
    srts_file: Mapped[str | None] = mapped_column(String(100))

    voice: Mapped[Voice | None] = relationship(foreign_keys=[voice_id])
    emotion: Mapped[Voice | None] = relationship(foreign_keys=[emotion_id])

    def __str__(self) -> str:
        return f"{self.audio_file or self.model_name} ({self.id})"


class Video(_ProcessedMediaRecord, Base):
    __tablename__ = "digital_human_video"

    avatar_id: Mapped[UUID] = mapped_column(_foreign_key("digital_human_avatar.id"), index=True)
    audio_file_id: Mapped[UUID | None] = mapped_column(
        _foreign_key("digital_human_audio.id"), index=True
    )
    model_name: Mapped[str] = mapped_column(String(255), default="")
    disable_mouse: Mapped[bool] = mapped_column(default=False)
    video_script: Mapped[str] = mapped_column(Text, default="")
    timeline: Mapped[str] = mapped_column(Text, default="")
    background: Mapped[str | None] = mapped_column(String(50).evaluates_none(), default="")
    seq_format: Mapped[str] = mapped_column(String(50), default="mp4")
    image_seq: Mapped[str | None] = mapped_column(String(100))
    video_format: Mapped[str] = mapped_column(String(50), default="mp4")
    video_file: Mapped[str | None] = mapped_column(String(100))

    avatar: Mapped[Avatar] = relationship()
    audio_file: Mapped[Audio | None] = relationship()


class Client(_OwnedAsset, Base):
    __tablename__ = "digital_human_client"
    __table_args__ = (UniqueConstraint("platform", "version", "build_number"),)

    platform: Mapped[str] = mapped_column(String(20))
    version: Mapped[str] = mapped_column(String(50))
    build_number: Mapped[str] = mapped_column(String(125))
    is_required: Mapped[bool] = mapped_column(default=False)
    is_active: Mapped[bool] = mapped_column(default=True)
    zip_file: Mapped[str | None] = mapped_column(String(100))
    md5_checksum: Mapped[str] = mapped_column(String(32), default="")
    release_notes: Mapped[str | None] = mapped_column(Text)
    released_at: Mapped[datetime] = mapped_column(DjangoDateTime(), default=_now)


class Task(_Timestamps, Base):
    __tablename__ = "taskmanager_task"
    __table_args__ = (
        CheckConstraint("JSON_VALID(data) OR data IS NULL"),
        CheckConstraint("JSON_VALID(value) OR value IS NULL"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(500), default="")
    mission_id: Mapped[str] = mapped_column(String(500), default="")
    dependence: Mapped[str] = mapped_column(String(500), default="")
    dir: Mapped[str | None] = mapped_column(String(500))
    data: Mapped[Any | None] = mapped_column(DjangoJSON(none_as_null=True))
    value: Mapped[Any | None] = mapped_column(DjangoJSON(none_as_null=True))
    keep_file: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(String(255), default="")
    error: Mapped[str | None] = mapped_column(Text)
