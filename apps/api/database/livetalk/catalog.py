from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import create_livetalk_engine
from .models import Audio, Avatar, FrameSequence, Video, Voice


class Catalog:
    def __init__(self, session: Session) -> None:
        self._session = session

    def avatars(self) -> Sequence[Avatar]:
        query = (
            select(Avatar).where(Avatar.status == 1).order_by(Avatar.created_time.desc(), Avatar.id)
        )
        return self._session.scalars(query).all()

    def avatar(self, avatar_id: UUID) -> Avatar | None:
        return self._session.scalar(
            select(Avatar).where(Avatar.id == avatar_id, Avatar.status == 1)
        )

    def actions(self, avatar_id: UUID) -> Sequence[FrameSequence]:
        query = (
            select(FrameSequence)
            .where(
                FrameSequence.avatar_id == avatar_id,
                FrameSequence.status == 1,
                FrameSequence.isstatic.is_(False),
            )
            .order_by(FrameSequence.created_time.desc(), FrameSequence.id)
        )
        return self._session.scalars(query).all()

    def action(self, action_id: UUID) -> FrameSequence | None:
        query = select(FrameSequence).where(
            FrameSequence.id == action_id, FrameSequence.status == 1
        )
        return self._session.scalar(query)

    def voices(self, material_type: str) -> Sequence[Voice]:
        query = (
            select(Voice)
            .where(Voice.material_type == material_type, Voice.status == 1)
            .order_by(Voice.created_time.desc(), Voice.id)
        )
        return self._session.scalars(query).all()

    def timbre(self, voice_id: UUID) -> Voice | None:
        query = select(Voice).where(
            Voice.id == voice_id, Voice.status == 1, Voice.material_type == "timbre"
        )
        return self._session.scalar(query)

    def audios(self, *, limit: int, offset: int) -> Sequence[Audio]:
        query = (
            select(Audio).where(Audio.status == 1).order_by(Audio.created_time.desc(), Audio.id)
            .limit(limit).offset(offset)
        )
        return self._session.scalars(query).all()

    def audio(self, audio_id: UUID) -> Audio | None:
        return self._session.scalar(select(Audio).where(Audio.id == audio_id, Audio.status == 1))

    def videos(self, *, limit: int, offset: int) -> Sequence[Video]:
        query = (
            select(Video).where(Video.status == 1).order_by(Video.created_time.desc(), Video.id)
            .limit(limit).offset(offset)
        )
        return self._session.scalars(query).all()

    def video(self, video_id: UUID) -> Video | None:
        return self._session.scalar(select(Video).where(Video.id == video_id, Video.status == 1))


@contextmanager
def read_catalog(database_path: str | Path) -> Iterator[Catalog]:
    engine = create_livetalk_engine(database_path, read_only=True)
    try:
        with Session(engine) as session:
            yield Catalog(session)
    finally:
        engine.dispose()
