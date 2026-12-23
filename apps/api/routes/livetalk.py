from __future__ import annotations

import json
import re
from contextlib import AsyncExitStack, asynccontextmanager
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID, uuid4
import wave

import anyio
import httpx
from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from opentalking.core.config import Settings
from opentalking.export_store import PROJECT_MEDIA_KEY, create_video_export_from_file
from opentalking.providers.synthesis.omnirt import auth_headers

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


async def _retrieve_avatars(client: httpx.AsyncClient) -> list[dict]:
    avatars = _payload(await client.get("avatar/retrieve")).get("avatars")
    if not isinstance(avatars, list):
        raise HTTPException(status_code=502, detail="LiveTalk 未返回形象列表。")
    return avatars


async def _proxy_media(request: Request, path: str, params: dict[str, str]) -> StreamingResponse | Response:
    stack = AsyncExitStack()
    try:
        client = await stack.enter_async_context(_client(request.app.state.settings))
        headers = {"Accept-Encoding": "identity"}
        if media_range := request.headers.get("Range"):
            headers["Range"] = media_range
        upstream = await stack.enter_async_context(client.stream("GET", path, params=params, headers=headers))
        forwarded = {
            name: upstream.headers[name]
            for name in ("content-type", "content-length", "content-range", "accept-ranges", "cache-control", PREVIEW_ALPHA_MODE_HEADER)
            if name in upstream.headers
        }
        if upstream.status_code == 416:
            await stack.aclose()
            forwarded.pop("content-length", None)
            return Response(status_code=416, headers=forwarded)
        if upstream.status_code == 404 or "json" in upstream.headers.get("content-type", ""):
            raise HTTPException(status_code=404, detail="LiveTalk 视频素材不可用。")
        if not upstream.is_success:
            raise HTTPException(status_code=502, detail=f"LiveTalk 无法读取视频素材（HTTP {upstream.status_code}）。")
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


def _video_models(settings: Settings) -> tuple[str, ...]:
    return OMNIRT_VIDEO_MODELS if settings.offline_video_backend == "omnirt" else VIDEO_MODELS


@router.get("/avatars")
async def list_avatars(request: Request):
    settings = request.app.state.settings
    async with _client(settings) as client:
        avatars = await _retrieve_avatars(client)
    return {"video_models": _video_models(settings), "items": [
        {
            "id": avatar["id"],
            "name": avatar["name"],
            "width": avatar.get("width"),
            "height": avatar.get("height"),
            "preview_url": f"{ROUTE}/avatars/{avatar['id']}/preview" if avatar.get("video_file") else None,
            "poster_url": f"{ROUTE}/avatars/{avatar['id']}/poster" if avatar.get("image_file") or avatar.get("video_file") else None,
        }
        for avatar in avatars
    ]}


@router.get("/avatars/{avatar_id}/preview", response_model=None)
async def preview_avatar(avatar_id: UUID, request: Request):
    return await _proxy_media(request, "avatar/stream", {"avatar_id": str(avatar_id)})


@router.get("/avatars/{avatar_id}/poster", response_model=None)
async def avatar_poster(avatar_id: UUID, request: Request):
    return await _proxy_media(request, "avatar/poster", {"avatar_id": str(avatar_id)})


@router.get("/avatars/{avatar_id}/actions")
async def list_actions(avatar_id: UUID, request: Request):
    async with _client(request.app.state.settings) as client:
        result = _payload(await client.get("framesequence/retrieve", params={"avatar_id": str(avatar_id), "isstatic": "false"}))
    actions = result.get("videos")
    if not isinstance(actions, list):
        raise HTTPException(status_code=502, detail="LiveTalk 未返回动作素材列表。")
    return {"items": [
        {
            "id": action["id"], "name": action["name"], "kind": "video", "duration": action.get("duration"),
            "packed_alpha": action.get("packed_alpha"),
            "url": f"{ROUTE}/actions/{action['id']}/media",
            "poster_url": f"{ROUTE}/actions/{action['id']}/poster",
        }
        for action in actions if str(action.get("avatar_id")) == str(avatar_id)
    ]}


@router.get("/actions/{action_id}/media", response_model=None)
async def get_action_media(action_id: UUID, request: Request):
    return await _proxy_media(request, "framesequence/stream", {"framesequence_id": str(action_id)})


@router.get("/actions/{action_id}/poster", response_model=None)
async def action_poster(action_id: UUID, request: Request):
    return await _proxy_media(request, "framesequence/poster", {"framesequence_id": str(action_id)})


@router.get("/voices")
async def list_voices(request: Request, material_type: Literal["timbre", "emotion"] = "timbre"):
    async with _client(request.app.state.settings) as client:
        result = _payload(await client.get("voice/retrieve", params={"material_type": material_type}))
    voices = result.get("voices")
    if not isinstance(voices, list):
        raise HTTPException(status_code=502, detail="LiveTalk 未返回语音素材列表。")
    return {"items": [
        {
            "id": voice["id"],
            "name": voice["name"],
            "description": voice.get("description"),
            "sample_url": f"{ROUTE}/voices/{voice['id']}/sample" if material_type == "timbre" and voice.get("wav_file") else None,
        }
        for voice in voices
    ]}


@router.get("/voices/{voice_id}/sample")
async def play_voice_sample(voice_id: UUID, request: Request):
    settings = request.app.state.settings
    async with _client(settings) as client:
        async with client.stream("GET", "voice/stream", params={"voice_id": str(voice_id)}) as upstream:
            if upstream.status_code == 404:
                raise HTTPException(status_code=404, detail="该音色的试听文件不可用。")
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

    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(_client(settings))
        live_avatar_id = await _resolve_avatar(client, settings, avatar_id, avatar_name)
        if snapshot is not None:
            snapshot["avatar"] = {**snapshot["avatar"], "id": live_avatar_id}
            snapshot["title"] = title
            snapshot["model"] = model
            snapshot["voiceId"] = voice
            snapshot["output"]["format"] = vformat
            if fps is not None:
                snapshot["output"]["fps"] = fps
        filename = audio_file.filename or "audio.wav"
        uploaded = _payload(await client.post("audio/upload", data={
            "model_name": "upload", "message": message, "voice": voice,
        }, files={"audio_file": (filename, audio_file.file, audio_file.content_type)}))
        audio_id = _media_id(uploaded, "audio_file")
        video_request = {
            "avatar_id": live_avatar_id, "audio_id": audio_id, "model_name": model, "vformat": vformat,
        }
        if vscript:
            video_request["vscript"] = vscript
        if fps is not None:
            video_request["timeline"] = timeline
            video_request["fps"] = fps
        render_client = await stack.enter_async_context(_omnirt_client(settings)) if use_omnirt else client
        service = "OmniRT" if use_omnirt else "LiveTalk"
        video = _payload(await render_client.post(video_create_url, json=video_request), service)
        video_id = _media_id(video, "video_file", service)

        with TemporaryDirectory(prefix="opentalking-offline-video-") as directory:
            path = Path(directory) / f"video.{vformat}"
            async with render_client.stream("GET", video_stream_url, params={"video_id": video_id}) as upstream:
                async with await anyio.open_file(path, "wb") as output:
                    async for chunk in _media_chunks(upstream, settings.export_max_bytes, service):
                        await output.write(chunk)
            duration = video.get("duration")
            item = await run_in_threadpool(
                create_video_export_from_file, settings.exports_dir, source=path,
                mime_type=VIDEO_FORMAT_MIME_TYPES[vformat],
                kind="video_creation", title=title, duration_sec=duration if isinstance(duration, (int, float)) else None,
                session_id=None, avatar_id=live_avatar_id if snapshot is not None else avatar_id,
                model=model, max_bytes=settings.export_max_bytes, project=snapshot, project_media=media_files,
            )
    return {**item, "download_url": f"/exports/videos/{item['id']}/download"}
