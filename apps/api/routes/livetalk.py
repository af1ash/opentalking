from __future__ import annotations

import json
import logging
import re
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO, Literal
from uuid import UUID, uuid4
import wave

import anyio
import httpx
from fastapi import APIRouter, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from apps.api.database.livetalk.catalog import read_catalog
from apps.api.database.livetalk.models import Audio, FrameSequence, Video
from apps.api.services.livetalk_media import local_media_path, make_poster, save_local_media, video_info
from opentalking.core.config import OfflineVideoCatalogSource, Settings
from opentalking.export_store import PROJECT_MEDIA_KEY, create_video_export_from_file, delete_video_export
from opentalking.providers.synthesis.omnirt import auth_headers

logger = logging.getLogger(__name__)
ROUTE = "/offline-video/livetalk"
router = APIRouter(prefix=ROUTE, tags=["offline-video"])
VIDEO_MODELS = ("musetalk", "latentsync")
OMNIRT_VIDEO_MODELS = ("latentsync",)
OMNIRT_TTS_PATH = "/v1/text2audio/indextts"
OMNIRT_VIDEO_PATH = "/v1/audio2video/latentsync"
VIDEO_FORMAT_MIME_TYPES = {
    "mov": "video/quicktime",
    "mkv": "video/x-matroska",
    "mp4": "video/mp4",
}
TIMELINE_FPS_OPTIONS = {24, 30, 50}
DEFAULT_TIMELINE_FPS = 24
AUDIO_ID_HEADER = "X-LiveTalk-Audio-Id"
TTS_MODEL_HEADER = "X-LiveTalk-TTS-Model"
OFFLINE_AUDIO_ID_HEADER = "X-Offline-Audio-Id"
OFFLINE_TTS_MODEL_HEADER = "X-Offline-TTS-Model"
PREVIEW_ALPHA_MODE_HEADER = "X-Preview-Alpha-Mode"
EXPOSED_HEADERS = (
    AUDIO_ID_HEADER, TTS_MODEL_HEADER, OFFLINE_AUDIO_ID_HEADER, OFFLINE_TTS_MODEL_HEADER, PREVIEW_ALPHA_MODE_HEADER,
)


class SpeechRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    voice_id: UUID
    duration_factor: float = Field(default=1.0, ge=0.5, le=2.0)
    emo_alpha: float = Field(default=1.0, ge=0.0, le=1.0)
    emo_prompt_id: UUID | None = None

    @field_validator("emo_prompt_id", mode="before")
    @classmethod
    def normalize_empty_emotion(cls, value):
        return None if value == "" else value


@asynccontextmanager
async def _client(settings: Settings):
    url = settings.livetalk_base_url.strip().rstrip("/")
    if not url:
        raise HTTPException(status_code=503, detail="请配置 OPENTALKING_LIVETALK_BASE_URL。")
    token = settings.livetalk_api_token.get_secret_value().strip()
    headers = {"Authorization": f"Token {token}"} if token else {}
    try:
        async with httpx.AsyncClient(
            base_url=f"{url}/digital-human/api/",
            headers=headers,
            timeout=httpx.Timeout(2400, connect=10),
            trust_env=False,
        ) as client:
            yield client
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="LiveTalk 请求超时。") from exc
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail="无法连接 LiveTalk，请检查服务地址。") from exc


def _omnirt_url(settings: Settings, path: str) -> httpx.URL:
    override = settings.offline_video_omnirt_tts_url.strip() if path == OMNIRT_TTS_PATH else ""
    offline_endpoint = settings.offline_video_omnirt_endpoint.strip()
    if override:
        address = override
        config = "OPENTALKING_OFFLINE_VIDEO_OMNIRT_TTS_URL"
    elif offline_endpoint:
        address = offline_endpoint
        config = "OPENTALKING_OFFLINE_VIDEO_OMNIRT_ENDPOINT"
    else:
        address = settings.omnirt_endpoint.strip() or settings.offline_video_omnirt_dotenv_endpoint
        config = "OMNIRT_ENDPOINT"
    if not address:
        raise HTTPException(
            status_code=503,
            detail="OpenTalking API 未读取到离线 OmniRT 地址。请在当前配置文件中设置 OPENTALKING_OFFLINE_VIDEO_OMNIRT_ENDPOINT 或 OMNIRT_ENDPOINT。",
        )
    try:
        url = httpx.URL(address)
    except httpx.InvalidURL as exc:
        raise HTTPException(status_code=503, detail=f"请正确配置 {config}。") from exc
    if url.scheme not in {"http", "https"} or not url.host:
        raise HTTPException(status_code=503, detail=f"请配置 {config}，使用 HTTP 或 HTTPS 地址。")
    if override:
        return url
    return url.copy_with(path=f"{url.path.rstrip('/')}{path}", query=None, fragment=None)


@asynccontextmanager
async def _omnirt_client(settings: Settings):
    try:
        async with httpx.AsyncClient(
            headers=auth_headers(settings), timeout=httpx.Timeout(2400, connect=10), trust_env=False,
        ) as client:
            yield client
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="OmniRT 请求超时。") from exc
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail="无法连接 OmniRT，请检查服务地址。") from exc


def _payload(response: httpx.Response, service: str = "LiveTalk") -> dict:
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=502, detail=f"{service} 返回了无效的响应（HTTP {response.status_code}）。")
    if not response.is_success or body.get("status", "success") != "success":
        message = body.get("message") or body.get("detail") or f"HTTP {response.status_code}"
        raise HTTPException(status_code=502, detail=f"{service}：{message}")
    result = body.get("data", body)
    if not isinstance(result, dict):
        raise HTTPException(status_code=502, detail=f"{service} 未返回任务数据。")
    return result


def _media_id(record: dict, field: str, service: str = "LiveTalk") -> str:
    try:
        if not record.get(field):
            raise ValueError
        return str(UUID(str(record.get("id"))))
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=f"{service} 未返回可用的媒体文件。") from exc


def _speech_payload(body: SpeechRequest, model: str) -> dict:
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="请输入配音文本。")
    return {
        **body.model_dump(mode="json", exclude={"text"}, exclude_none=True),
        "message": text,
        "model_name": model,
    }


async def _resolve_avatar(client: httpx.AsyncClient, settings: Settings, avatar_id: str, avatar_name: str) -> str:
    avatars = await _retrieve_avatars(client)
    if any(str(item["id"]) == avatar_id for item in avatars):
        return avatar_id
    configured = settings.livetalk_avatar_ids.get(avatar_id)
    if configured is not None:
        return str(configured)
    matching = [item for item in avatars if avatar_name.strip() and item.get("name") == avatar_name.strip()]
    if len(matching) != 1:
        raise HTTPException(status_code=400, detail="请在 LiveTalk 准备同名形象，或配置 OPENTALKING_LIVETALK_AVATAR_IDS。")
    return str(matching[0]["id"])


async def _media_chunks(response: httpx.Response, max_bytes: int, service: str = "LiveTalk"):
    if not response.is_success or "json" in response.headers.get("content-type", ""):
        await response.aread()
        _payload(response, service)
        raise HTTPException(status_code=502, detail=f"{service} 未返回媒体流。")
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > max_bytes:
            raise HTTPException(status_code=413, detail=f"{service} 生成的媒体超过大小限制。")
        yield chunk
    if size == 0:
        raise HTTPException(status_code=502, detail=f"{service} 返回的媒体文件为空。")


def _catalog_items(response: httpx.Response, key: str, label: str) -> list[dict]:
    items = _payload(response).get(key)
    if not isinstance(items, list) or any(
        not isinstance(item, dict) or not item.get("id") or "name" not in item for item in items
    ):
        raise HTTPException(status_code=502, detail=f"LiveTalk 未返回有效的{label}列表。")
    return items


async def _retrieve_avatars(client: httpx.AsyncClient) -> list[dict]:
    return _catalog_items(await client.get("avatar/retrieve"), "avatars", "形象")


def _catalog_source(request: Request, source: OfflineVideoCatalogSource | None = None) -> OfflineVideoCatalogSource:
    return source or request.app.state.settings.offline_video_catalog_source


def _asset_url(path: str, source: OfflineVideoCatalogSource | None) -> str:
    return f"{ROUTE}/{path}?source={source}" if source else f"{ROUTE}/{path}"


async def _proxy_media(request: Request, path: str, params: dict[str, str]) -> Response:
    stack = AsyncExitStack()
    try:
        client = await stack.enter_async_context(_client(request.app.state.settings))
        headers = {"Accept-Encoding": "identity"}
        if media_range := request.headers.get("Range"):
            headers["Range"] = media_range
        upstream = await stack.enter_async_context(client.stream("GET", path, params=params, headers=headers))
        forwarded = {
            name: upstream.headers[name]
            for name in (
                "content-type", "content-length", "content-range", "accept-ranges",
                "cache-control", PREVIEW_ALPHA_MODE_HEADER,
            )
            if name in upstream.headers
        }
        forwarded["X-Content-Type-Options"] = "nosniff"
        if upstream.status_code == 416:
            await stack.aclose()
            forwarded.pop("content-length", None)
            return Response(status_code=416, headers=forwarded)
        if upstream.status_code == 404 or (upstream.is_success and "json" in upstream.headers.get("content-type", "")):
            raise HTTPException(status_code=404, detail="LiveTalk 视频素材不可用。")
        if not upstream.is_success:
            raise HTTPException(
                status_code=502, detail=f"LiveTalk 无法读取视频素材（HTTP {upstream.status_code}）。",
            )
    except BaseException as error:
        with anyio.CancelScope(shield=True):
            await stack.__aexit__(type(error), error, error.__traceback__)
        raise

    async def body():
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            with anyio.CancelScope(shield=True):
                await stack.aclose()

    return StreamingResponse(body(), status_code=upstream.status_code, headers=forwarded)


@contextmanager
def _local_catalog(request: Request):
    settings: Settings = request.app.state.settings
    try:
        with read_catalog(settings.livetalk_sqlite_path) as catalog:
            yield catalog
    except (OSError, SQLAlchemyError) as exc:
        logger.warning("Unable to read the local LiveTalk asset catalog", exc_info=True)
        raise HTTPException(
            status_code=503,
            detail="无法读取离线素材数据库，请检查 OPENTALKING_LIVETALK_SQLITE_PATH。",
        ) from exc


def _media_root(request: Request) -> Path:
    settings: Settings = request.app.state.settings
    if settings.livetalk_media_root:
        return Path(settings.livetalk_media_root).expanduser().resolve()
    return Path(settings.livetalk_sqlite_path).expanduser().resolve().parent


def _media_file_response(path: Path | None) -> FileResponse:
    if path is None:
        raise HTTPException(status_code=404, detail="本地素材文件不可用。")
    return FileResponse(path, headers={"X-Content-Type-Options": "nosniff"})


@router.get("/audios")
def list_local_audios(request: Request, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    with _local_catalog(request) as catalog:
        return {"items": [
            {
                "id": audio.id,
                "model_name": audio.model_name,
                "message": audio.message,
                "voice_id": audio.voice_id,
                "emotion_id": audio.emotion_id,
                "duration_factor": audio.duration_factor,
                "emo_alpha": audio.emo_alpha,
                "process_status": audio.process_status,
                "created_time": audio.created_time,
                "media_url": _asset_url(f"audios/{audio.id}/media", None) if audio.audio_file else None,
            }
            for audio in catalog.audios(limit=limit, offset=offset)
        ]}


@router.get("/audios/{audio_id}/media", response_model=None)
def get_local_audio_media(request: Request, audio_id: UUID):
    with _local_catalog(request) as catalog:
        audio = catalog.audio(audio_id)
        path = local_media_path(_media_root(request), audio.audio_file, "audio") if audio else None
    return _media_file_response(path)


@router.get("/videos")
def list_local_videos(request: Request, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    with _local_catalog(request) as catalog:
        return {"items": [
            {
                "id": video.id,
                "avatar_id": video.avatar_id,
                "audio_id": video.audio_file_id,
                "model_name": video.model_name,
                "video_format": video.video_format,
                "video_script": video.video_script,
                "timeline": video.timeline,
                "process_status": video.process_status,
                "created_time": video.created_time,
                "media_url": _asset_url(f"videos/{video.id}/media", None) if video.video_file else None,
            }
            for video in catalog.videos(limit=limit, offset=offset)
        ]}


@router.get("/videos/{video_id}/media", response_model=None)
def get_local_video_media(request: Request, video_id: UUID):
    with _local_catalog(request) as catalog:
        video = catalog.video(video_id)
        path = local_media_path(_media_root(request), video.video_file, "video") if video else None
    return _media_file_response(path)


def _poster_response(*sources: tuple[Path | None, bool]) -> Response:
    for path, packed_alpha in sources:
        if path is None:
            continue
        poster = make_poster(path, packed_alpha=packed_alpha)
        if poster is not None:
            content, content_type = poster
            headers = {"Cache-Control": "private, max-age=300"}
            if packed_alpha:
                headers[PREVIEW_ALPHA_MODE_HEADER] = "straight"
            return Response(content, media_type=content_type, headers=headers)
    raise HTTPException(status_code=404, detail="本地素材封面不可用。")


def _avatar_media_path(request: Request, avatar_id: UUID) -> Path | None:
    with _local_catalog(request) as catalog:
        avatar = catalog.avatar(avatar_id)
    return local_media_path(_media_root(request), avatar.video_file, "image", "video") if avatar else None


def _action_video_paths(root: Path, action: FrameSequence) -> tuple[Path | None, Path | None]:
    original = local_media_path(root, action.video_file, "video")
    preview = local_media_path(root, action.video_mp4, "video")
    return preview, original


def _action_preview_info(preview: Path | None, original: Path | None) -> tuple[float | None, bool]:
    selected = video_info(preview or original)
    source = video_info(original) if preview and preview != original and selected else None
    packed_alpha = bool(
        selected and source
        and selected.width == 2 * source.width
        and selected.height == source.height
    )
    return selected.duration if selected else None, packed_alpha


def _video_models(settings: Settings) -> tuple[str, ...]:
    return OMNIRT_VIDEO_MODELS if settings.offline_video_backend == "omnirt" else VIDEO_MODELS


def _local_avatars(request: Request, source: OfflineVideoCatalogSource | None):
    with _local_catalog(request) as catalog:
        avatars = catalog.avatars()
    return [
        {
            "id": str(avatar.id),
            "name": avatar.name,
            "width": avatar.width,
            "height": avatar.height,
            "preview_url": _asset_url(f"avatars/{avatar.id}/preview", source) if avatar.video_file else None,
            "poster_url": _asset_url(f"avatars/{avatar.id}/poster", source) if avatar.video_file else None,
        }
        for avatar in avatars
    ]


@router.get("/avatars")
async def list_avatars(request: Request, source: OfflineVideoCatalogSource | None = None):
    settings = request.app.state.settings
    if _catalog_source(request, source) == "local":
        items = await run_in_threadpool(_local_avatars, request, source)
    else:
        async with _client(settings) as client:
            avatars = await _retrieve_avatars(client)
        items = [
            {
                "id": str(avatar["id"]),
                "name": avatar["name"],
                "width": avatar.get("width"),
                "height": avatar.get("height"),
                "preview_url": _asset_url(f"avatars/{avatar['id']}/preview", "livetalk")
                if avatar.get("video_file") else None,
                "poster_url": _asset_url(f"avatars/{avatar['id']}/poster", "livetalk")
                if avatar.get("image_file") or avatar.get("video_file") else None,
            }
            for avatar in avatars
        ]
    return {"items": items, "video_models": _video_models(settings)}


def _local_avatar_preview(request: Request, avatar_id: UUID) -> FileResponse:
    return _media_file_response(_avatar_media_path(request, avatar_id))


@router.get("/avatars/{avatar_id}/preview", response_model=None)
async def preview_avatar(avatar_id: UUID, request: Request, source: OfflineVideoCatalogSource | None = None):
    if _catalog_source(request, source) == "livetalk":
        return await _proxy_media(request, "avatar/stream", {"avatar_id": str(avatar_id)})
    return await run_in_threadpool(_local_avatar_preview, request, avatar_id)


def _local_avatar_poster(request: Request, avatar_id: UUID) -> Response:
    return _poster_response((_avatar_media_path(request, avatar_id), False))


@router.get("/avatars/{avatar_id}/poster", response_model=None)
async def avatar_poster(avatar_id: UUID, request: Request, source: OfflineVideoCatalogSource | None = None):
    if _catalog_source(request, source) == "livetalk":
        return await _proxy_media(request, "avatar/poster", {"avatar_id": str(avatar_id)})
    return await run_in_threadpool(_local_avatar_poster, request, avatar_id)


def _action_item(
    action_id: str, name: str, duration: float | None,
    packed_alpha: bool | None, source: OfflineVideoCatalogSource | None,
) -> dict:
    return {
        "id": action_id,
        "name": name,
        "kind": "video",
        "duration": duration,
        "packed_alpha": packed_alpha,
        "url": _asset_url(f"actions/{action_id}/media", source),
        "poster_url": _asset_url(f"actions/{action_id}/poster", source),
    }


def _local_actions(avatar_id: UUID, request: Request, source: OfflineVideoCatalogSource | None):
    with _local_catalog(request) as catalog:
        actions = catalog.actions(avatar_id)
    root = _media_root(request)
    items = []
    for action in actions:
        duration, packed_alpha = _action_preview_info(*_action_video_paths(root, action))
        items.append(_action_item(str(action.id), action.name, duration, packed_alpha, source))
    return items


@router.get("/avatars/{avatar_id}/actions")
async def list_actions(avatar_id: UUID, request: Request, source: OfflineVideoCatalogSource | None = None):
    if _catalog_source(request, source) == "local":
        return {"items": await run_in_threadpool(_local_actions, avatar_id, request, source)}
    async with _client(request.app.state.settings) as client:
        response = await client.get("framesequence/retrieve", params={"avatar_id": str(avatar_id), "isstatic": "false"})
    actions = _catalog_items(response, "videos", "动作素材")
    return {"items": [
        _action_item(str(action["id"]), action["name"], action.get("duration"), action.get("packed_alpha"), "livetalk")
        for action in actions if str(action.get("avatar_id")) == str(avatar_id)
    ]}


def _local_action_paths(request: Request, action_id: UUID):
    with _local_catalog(request) as catalog:
        action = catalog.action(action_id)
    if action is None:
        raise HTTPException(status_code=404, detail="本地动作素材不存在。")
    root = _media_root(request)
    return root, action, _action_video_paths(root, action)


def _local_action_media(action_id: UUID, request: Request):
    _, _, (preview, original) = _local_action_paths(request, action_id)
    return _media_file_response(preview or original)


@router.get("/actions/{action_id}/media", response_model=None)
async def get_action_media(action_id: UUID, request: Request, source: OfflineVideoCatalogSource | None = None):
    if _catalog_source(request, source) == "livetalk":
        return await _proxy_media(request, "framesequence/stream", {"framesequence_id": str(action_id)})
    return await run_in_threadpool(_local_action_media, action_id, request)


def _local_action_poster(action_id: UUID, request: Request):
    root, action, (preview, original) = _local_action_paths(request, action_id)
    _, packed_alpha = _action_preview_info(preview, original)
    thumbnail = local_media_path(root, action.video_gif, "image")
    return _poster_response((preview, packed_alpha), (original, False), (thumbnail, False))


@router.get("/actions/{action_id}/poster", response_model=None)
async def get_action_poster(action_id: UUID, request: Request, source: OfflineVideoCatalogSource | None = None):
    if _catalog_source(request, source) == "livetalk":
        return await _proxy_media(request, "framesequence/poster", {"framesequence_id": str(action_id)})
    return await run_in_threadpool(_local_action_poster, action_id, request)


def _voice_item(
    voice_id: str, name: str, description: str | None,
    has_sample: bool, source: OfflineVideoCatalogSource | None,
) -> dict:
    return {
        "id": voice_id,
        "name": name,
        "description": description,
        "sample_url": _asset_url(f"voices/{voice_id}/sample", source) if has_sample else None,
    }


def _local_voices(request: Request, material_type: str, source: OfflineVideoCatalogSource | None):
    with _local_catalog(request) as catalog:
        voices = catalog.voices(material_type)
    return [
        _voice_item(str(voice.id), voice.name, voice.description, material_type == "timbre" and bool(voice.wav_file), source)
        for voice in voices
    ]


@router.get("/voices")
async def list_voices(
    request: Request,
    material_type: Literal["timbre", "emotion"] = "timbre",
    source: OfflineVideoCatalogSource | None = None,
):
    if _catalog_source(request, source) == "local":
        return {"items": await run_in_threadpool(_local_voices, request, material_type, source)}
    async with _client(request.app.state.settings) as client:
        response = await client.get("voice/retrieve", params={"material_type": material_type})
    voices = _catalog_items(response, "voices", "语音素材")
    return {"items": [
        _voice_item(
            str(voice["id"]), voice["name"], voice.get("description"),
            material_type == "timbre" and bool(voice.get("wav_file")), "livetalk",
        )
        for voice in voices
    ]}


def _local_voice_sample(voice_id: UUID, request: Request):
    with _local_catalog(request) as catalog:
        voice = catalog.timbre(voice_id)
    path = local_media_path(_media_root(request), voice.wav_file, "audio") if voice else None
    if path is not None and path.stat().st_size > request.app.state.settings.video_creation_audio_max_bytes:
        raise HTTPException(status_code=413, detail="音色试听文件超过大小限制。")
    return _media_file_response(path)


@router.get("/voices/{voice_id}/sample")
async def play_voice_sample(voice_id: UUID, request: Request, source: OfflineVideoCatalogSource | None = None):
    if _catalog_source(request, source) == "local":
        return await run_in_threadpool(_local_voice_sample, voice_id, request)
    settings = request.app.state.settings
    async with _client(settings) as client:
        async with client.stream("GET", "voice/stream", params={"voice_id": str(voice_id)}) as upstream:
            if upstream.status_code == 404:
                raise HTTPException(status_code=404, detail="该 LiveTalk 音色的试听文件不可用。")
            sample = b"".join([chunk async for chunk in _media_chunks(upstream, settings.video_creation_audio_max_bytes)])
            content_type = upstream.headers.get("content-type", "").split(";", 1)[0]
    return Response(sample, media_type=content_type if content_type.startswith("audio/") else "audio/wav")


@router.post("/audio")
async def generate_audio(body: SpeechRequest, request: Request):
    settings = request.app.state.settings
    if settings.offline_video_backend == "omnirt":
        payload = _speech_payload(body, "indextts")
        url = _omnirt_url(settings, OMNIRT_TTS_PATH)
        async with _omnirt_client(settings) as client:
            async with client.stream("POST", url, params={"outformat": "raw"}, json=payload) as upstream:
                wav = b"".join([
                    chunk async for chunk in _media_chunks(upstream, settings.video_creation_audio_max_bytes, "OmniRT")
                ])
        try:
            with wave.open(BytesIO(wav), "rb") as recording:
                if not recording.readframes(1):
                    raise wave.Error("empty waveform")
        except (wave.Error, EOFError) as exc:
            raise HTTPException(status_code=502, detail="OmniRT IndexTTS 未返回有效的 WAV 文件。") from exc
        return Response(wav, media_type="audio/wav", headers={
            OFFLINE_AUDIO_ID_HEADER: str(uuid4()),
            OFFLINE_TTS_MODEL_HEADER: "indextts",
        })

    payload = _speech_payload(body, settings.livetalk_tts_model)
    async with _client(settings) as client:
        audio = _payload(await client.post("audio/create", json=payload))
        audio_id = _media_id(audio, "audio_file")
        async with client.stream("GET", "audio/stream", params={"audio_id": audio_id}) as upstream:
            wav = b"".join([chunk async for chunk in _media_chunks(upstream, settings.video_creation_audio_max_bytes)])
    return Response(wav, media_type="audio/wav", headers={
        AUDIO_ID_HEADER: audio_id,
        TTS_MODEL_HEADER: settings.livetalk_tts_model,
    })


def _parse_project(project_json: str, uploads: list[UploadFile], max_bytes: int):
    if not project_json and not uploads:
        return None, {}
    try:
        project = json.loads(project_json)
        json.dumps(project, allow_nan=False)
        if not isinstance(project, dict) or project.get("version") != 1:
            raise ValueError("unsupported project version")
        if not all(isinstance(project.get(key), dict) for key in ("avatar", "output", "composition", "timeline")):
            raise ValueError("missing project settings")
        if not isinstance(project.get("blocks"), list):
            raise ValueError("missing script blocks")
        editor = project["timeline"]
        clips, imports = editor.get("clips"), editor.get("imports")
        if not isinstance(clips, list) or not isinstance(imports, list) or not clips:
            raise ValueError("invalid timeline")
        needed = set()
        for source in [*clips, *imports]:
            if not isinstance(source, dict):
                raise ValueError("invalid timeline source")
            if source.get("origin") in {"local_file", "narration"}:
                key = source.get("mediaKey")
                if not isinstance(key, str) or not PROJECT_MEDIA_KEY.fullmatch(key):
                    raise ValueError("missing project media key")
                needed.add(key)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="离线视频配置无效。") from exc

    media = {upload.filename: upload for upload in uploads}
    if len(media) != len(uploads) or media.keys() != needed:
        raise HTTPException(status_code=400, detail="离线视频配置与素材文件不匹配。")
    if any(upload.size is None or upload.size <= 0 for upload in uploads):
        raise HTTPException(status_code=400, detail="项目素材文件为空。")
    if sum(upload.size or 0 for upload in uploads) > max_bytes:
        raise HTTPException(status_code=413, detail="项目素材超过大小限制。")
    project["mediaTypes"] = {}
    for key, upload in media.items():
        mime = (upload.content_type or "").split(";", 1)[0].lower().strip()
        project["mediaTypes"][key] = mime if re.fullmatch(r"(?:audio|video)/[a-z0-9.+-]+", mime) else "application/octet-stream"
    return project, {key: upload.file for key, upload in media.items()}


def _save_local_record(request: Request, record: Audio | Video, content: BinaryIO) -> None:
    try:
        save_local_media(request.app.state.settings.livetalk_sqlite_path, _media_root(request), record, content)
    except (OSError, SQLAlchemyError) as exc:
        logger.warning("Unable to store local LiveTalk media", exc_info=True)
        raise HTTPException(
            status_code=503,
            detail="无法写入本地素材，请检查 LiveTalk SQLite 和媒体目录的写入权限。",
        ) from exc


def _register_local_mix(
    request: Request, avatar_id: str, avatar_name: str, voice: str, message: str, content: BinaryIO,
) -> tuple[str, str]:
    configured_avatar_id = request.app.state.settings.livetalk_avatar_ids.get(avatar_id)
    try:
        local_avatar_id = UUID(avatar_id)
    except ValueError:
        local_avatar_id = None
    try:
        voice_id = UUID(voice)
    except ValueError:
        voice_id = None

    with _local_catalog(request) as catalog:
        avatar = catalog.avatar(local_avatar_id) if local_avatar_id else None
        if avatar is None and configured_avatar_id is not None:
            avatar = catalog.avatar(configured_avatar_id)
        if avatar is None and avatar_name.strip():
            matching = [candidate for candidate in catalog.avatars() if candidate.name == avatar_name.strip()]
            if len(matching) == 1:
                avatar = matching[0]
        if avatar is None:
            raise HTTPException(status_code=400, detail="本地素材库中找不到可用的数字人形象。")
        local_avatar_id = avatar.id
        if voice_id is not None and catalog.timbre(voice_id) is None:
            raise HTTPException(status_code=400, detail="本地素材库中找不到可用的音色。")

    audio_id = uuid4()
    _save_local_record(request, Audio(
        id=audio_id, model_name="upload", message=message, voice_id=voice_id, process_status="success",
    ), content)
    return str(local_avatar_id), str(audio_id)


def _register_local_video(request: Request, record: Video, path: Path) -> None:
    with path.open("rb") as content:
        _save_local_record(request, record, content)


@router.post("/video")
async def generate_video(
    request: Request,
    avatar_id: str = Form(...),
    avatar_name: str = Form(""),
    title: str = Form(""),
    model: str | None = Form(None),
    vformat: Literal["mov", "mkv", "mp4"] = Form("mp4"),
    vscript: str = Form(""),
    timeline: str = Form(""),
    message: str = Form(""),
    voice: str = Form("upload"),
    audio_file: UploadFile | None = File(None),
    project: str = Form(""),
    project_media: list[UploadFile] | None = File(None),
    source: OfflineVideoCatalogSource | None = None,
):
    settings = request.app.state.settings
    available_models = _video_models(settings)
    model = model if model is not None else available_models[0]
    if model not in available_models:
        raise HTTPException(status_code=400, detail=f"当前离线视频后端支持的模型：{'、'.join(available_models)}。")
    if audio_file is None:
        raise HTTPException(status_code=400, detail="请先生成或导入音频。")
    if audio_file.size is not None and not 0 < audio_file.size <= settings.video_creation_audio_max_bytes:
        raise HTTPException(status_code=413, detail="上传的音频为空或超过大小限制。")
    fps = None
    if timeline:
        try:
            config = json.loads(timeline)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="时间线 JSON 无效。") from exc
        if not isinstance(config, dict):
            raise HTTPException(status_code=400, detail="时间线 JSON 无效。")
        fps = config.get("fps", DEFAULT_TIMELINE_FPS)
        if type(fps) is not int or fps not in TIMELINE_FPS_OPTIONS:
            raise HTTPException(status_code=400, detail="时间线帧率仅支持 24、30 或 50 fps。")
    snapshot, media_files = _parse_project(project, project_media or [], settings.export_max_bytes)

    use_omnirt = settings.offline_video_backend == "omnirt"
    if use_omnirt:
        video_create_url = _omnirt_url(settings, OMNIRT_VIDEO_PATH)
        video_stream_url = _omnirt_url(settings, f"{OMNIRT_VIDEO_PATH}/stream")
    else:
        video_create_url = "video/create"
        video_stream_url = "video/stream"

    local_source = _catalog_source(request, source) == "local"
    async with AsyncExitStack() as stack:
        if local_source:
            live_avatar_id, audio_id = await run_in_threadpool(
                _register_local_mix, request, avatar_id, avatar_name, voice, message, audio_file.file,
            )
        else:
            client = await stack.enter_async_context(_client(settings))
            live_avatar_id = await _resolve_avatar(client, settings, avatar_id, avatar_name)
            filename = audio_file.filename or "audio.wav"
            uploaded = _payload(await client.post("audio/upload", data={
                "model_name": "upload", "message": message, "voice": voice,
            }, files={"audio_file": (filename, audio_file.file, audio_file.content_type)}))
            audio_id = _media_id(uploaded, "audio_file")
        if snapshot is not None:
            snapshot["avatar"] = {**snapshot["avatar"], "id": live_avatar_id}
            snapshot["title"] = title
            snapshot["model"] = model
            snapshot["voiceId"] = voice
            snapshot["output"]["format"] = vformat
            if fps is not None:
                snapshot["output"]["fps"] = fps
        video_request = {
            "avatar_id": live_avatar_id, "audio_id": audio_id, "model_name": model, "vformat": vformat,
        }
        if vscript:
            video_request["vscript"] = vscript
        if fps is not None:
            video_request["timeline"] = timeline
            video_request["fps"] = fps
        if use_omnirt:
            render_client = await stack.enter_async_context(_omnirt_client(settings))
        elif local_source:
            render_client = await stack.enter_async_context(_client(settings))
        else:
            render_client = client
        service = "OmniRT" if use_omnirt else "LiveTalk"
        video = _payload(await render_client.post(video_create_url, json=video_request), service)
        video_id = _media_id(video, "video_file", service)

        with TemporaryDirectory(prefix="opentalking-offline-video-") as directory:
            path = Path(directory) / f"video.{vformat}"
            async with render_client.stream("GET", video_stream_url, params={"video_id": video_id}) as upstream:
                async with await anyio.open_file(path, "wb") as output:
                    async for chunk in _media_chunks(upstream, settings.export_max_bytes, service):
                        await output.write(chunk)
            if path.stat().st_size == 0:
                raise HTTPException(status_code=502, detail=f"{service} 返回了空视频。")
            duration = video.get("duration")
            with anyio.CancelScope(shield=True):
                item = await run_in_threadpool(
                    create_video_export_from_file, settings.exports_dir, source=path,
                    mime_type=VIDEO_FORMAT_MIME_TYPES[vformat],
                    kind="video_creation", title=title, duration_sec=duration if isinstance(duration, (int, float)) else None,
                    session_id=None, avatar_id=live_avatar_id if local_source or snapshot is not None else avatar_id,
                    model=model, max_bytes=settings.export_max_bytes, project=snapshot, project_media=media_files,
                )
                if local_source and use_omnirt:
                    try:
                        await run_in_threadpool(_register_local_video, request, Video(
                            id=UUID(video_id), avatar_id=UUID(live_avatar_id), audio_file_id=UUID(audio_id),
                            model_name=model, video_format=vformat, video_script=vscript, timeline=timeline,
                            process_status="success",
                        ), path)
                    except (HTTPException, OSError):
                        await run_in_threadpool(delete_video_export, settings.exports_dir, item["id"])
                        raise
    result = {**item, "download_url": f"/exports/videos/{item['id']}/download"}
    if local_source:
        result.update(audio_id=audio_id, video_id=video_id)
    return result
