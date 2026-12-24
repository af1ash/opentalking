from __future__ import annotations

from functools import lru_cache
from io import BytesIO
from itertools import islice
from mimetypes import guess_type
from pathlib import Path
from shutil import copyfileobj
from typing import BinaryIO, NamedTuple

import av
from PIL import Image, ImageOps
from sqlalchemy.orm import Session

from apps.api.database.livetalk import create_livetalk_engine
from apps.api.database.livetalk.models import Audio, Video


def save_local_media(database: str | Path, root: Path, record: Audio | Video, content: BinaryIO) -> None:
    root = root.resolve()
    if isinstance(record, Audio):
        reference = Path("audios", str(record.id), "mixed.wav")
        record.audio_file = reference.as_posix()
    else:
        reference = Path("videos", str(record.id), f"rendered.{record.video_format}")
        record.video_file = reference.as_posix()

    target = root / reference
    if not target.resolve().is_relative_to(root):
        raise OSError("LiveTalk media path is outside its configured root.")
    engine = create_livetalk_engine(database)
    try:
        target.parent.mkdir(parents=True, exist_ok=False)
        try:
            with target.open("xb") as output:
                copyfileobj(content, output, length=1024 * 1024)
            with Session(engine) as session, session.begin():
                session.add(record)
        except BaseException:
            target.unlink(missing_ok=True)
            target.parent.rmdir()
            raise
    finally:
        engine.dispose()


def local_media_path(root: Path, reference: str | None, *media_kinds: str) -> Path | None:
    if not reference:
        return None
    try:
        path = (root / reference).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return None
    except (OSError, RuntimeError, ValueError):
        return None
    media_type = guess_type(path.name)[0] or ""
    if media_type == "image/svg+xml" or media_type.partition("/")[0] not in media_kinds:
        return None
    return path


class VideoInfo(NamedTuple):
    width: int
    height: int
    duration: float | None


def video_info(path: Path | None) -> VideoInfo | None:
    if path is None:
        return None
    try:
        return _video_info(path, path.stat().st_mtime_ns)
    except (av.FFmpegError, OSError, ValueError):
        return None


@lru_cache(maxsize=256)
def _video_info(path: Path, _modified_at: int) -> VideoInfo | None:
    with av.open(str(path)) as container:
        if not container.streams.video:
            return None
        stream = container.streams.video[0]
        duration = container.duration
        return VideoInfo(
            stream.width, stream.height, None if duration is None else duration / av.time_base
        )


def make_poster(path: Path, *, packed_alpha: bool = False) -> tuple[bytes, str] | None:
    try:
        return _make_poster(path, path.stat().st_mtime_ns, packed_alpha)
    except (av.FFmpegError, OSError, ValueError, Image.DecompressionBombError):
        return None


@lru_cache(maxsize=256)
def _make_poster(path: Path, _modified_at: int, packed_alpha: bool) -> tuple[bytes, str] | None:
    media_type = guess_type(path.name)[0] or ""
    if media_type.startswith("image/"):
        with Image.open(path) as original:
            image = ImageOps.exif_transpose(original)
            image.thumbnail((320, 320))
            transparent = "A" in image.getbands() or "transparency" in image.info
            return _encode_poster(image, transparent)

    image = _video_poster(path, packed_alpha)
    return _encode_poster(image, packed_alpha) if image is not None else None


def _video_poster(path: Path, packed_alpha: bool) -> Image.Image | None:
    first_image = None
    with av.open(str(path)) as container:
        if not container.streams.video:
            return None
        for frame in islice(container.decode(video=0), 12):
            if packed_alpha:
                packed = frame.to_image()
                width, height = packed.width // 2, packed.height
                mask = packed.crop((width, 0, width * 2, height)).getchannel("R")
                image = packed.crop((0, 0, width, height))
                image.thumbnail((320, 320))
                image.putalpha(mask.resize(image.size))
                visible = mask.getextrema()[1] > 16
            else:
                scale = min(1, 320 / max(frame.width, frame.height))
                image = frame.to_image(
                    width=max(1, round(frame.width * scale)),
                    height=max(1, round(frame.height * scale)),
                )
                visible = max(high for _, high in image.getextrema()) > 16

            rotation = getattr(frame, "rotation", 0)
            if rotation:
                image = image.rotate(rotation, expand=True)
            if visible:
                return image
            if first_image is None:
                first_image = image
    return first_image


def _encode_poster(image: Image.Image, transparent: bool) -> tuple[bytes, str]:
    output = BytesIO()
    if transparent:
        image.convert("RGBA").save(output, format="PNG", optimize=True)
        return output.getvalue(), "image/png"
    image.convert("RGB").save(output, format="JPEG", quality=80)
    return output.getvalue(), "image/jpeg"
