from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import anyio
import httpx
from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from opentalking.core.config import Settings
from opentalking.export_store import create_video_export_from_file

router = APIRouter(prefix="/offline-video/livetalk", tags=["offline-video"])
VIDEO_MODELS = {"musetalk", "latentsync"}


class SpeechRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    voice_id: UUID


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


def _payload(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=502, detail=f"LiveTalk 返回了无效的响应（HTTP {response.status_code}）。")
    if not response.is_success or body.get("status", "success") != "success":
        message = body.get("message") or body.get("detail") or f"HTTP {response.status_code}"
        raise HTTPException(status_code=502, detail=f"LiveTalk：{message}")
    result = body.get("data", body)
    if not isinstance(result, dict):
        raise HTTPException(status_code=502, detail="LiveTalk 未返回任务数据。")
    return result


def _media_id(record: dict, field: str) -> str:
    try:
        if not record.get(field):
            raise ValueError
        return str(UUID(str(record.get("id"))))
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="LiveTalk 未返回可用的媒体文件。") from exc


async def _create_audio(client: httpx.AsyncClient, settings: Settings, text: str, voice_id: UUID) -> str:
    if not text.strip():
        raise HTTPException(status_code=400, detail="请输入配音文本。")
    result = _payload(await client.post("audio/create", json={
        "message": text.strip(),
        "voice_id": str(voice_id),
        "model_name": settings.livetalk_tts_model,
    }))
    return _media_id(result, "audio_file")


async def _resolve_avatar(client: httpx.AsyncClient, settings: Settings, avatar_id: str, avatar_name: str) -> str:
    configured = settings.livetalk_avatar_ids.get(avatar_id)
    if configured is not None:
        return str(configured)
    avatars = _payload(await client.get("avatar/retrieve")).get("avatars")
    if not isinstance(avatars, list):
        raise HTTPException(status_code=502, detail="LiveTalk 未返回形象列表。")
    exact = next((item for item in avatars if item.get("id") == avatar_id), None)
    matching = [item for item in avatars if avatar_name.strip() and item.get("name") == avatar_name.strip()]
    avatar = exact or (matching[0] if len(matching) == 1 else None)
    if avatar is None:
        raise HTTPException(status_code=400, detail="请在 LiveTalk 准备同名形象，或配置 OPENTALKING_LIVETALK_AVATAR_IDS。")
    return str(avatar["id"])


async def _media_chunks(response: httpx.Response, max_bytes: int):
    if not response.is_success or "json" in response.headers.get("content-type", ""):
        await response.aread()
        _payload(response)
        raise HTTPException(status_code=502, detail="LiveTalk 未返回媒体流。")
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > max_bytes:
            raise HTTPException(status_code=413, detail="LiveTalk 生成的媒体超过大小限制。")
        yield chunk
    if size == 0:
        raise HTTPException(status_code=502, detail="LiveTalk 返回的媒体文件为空。")


@router.get("/voices")
async def list_voices(request: Request):
    async with _client(request.app.state.settings) as client:
        result = _payload(await client.get("voice/retrieve", params={"material_type": "timbre"}))
    voices = result.get("voices")
    if not isinstance(voices, list):
        raise HTTPException(status_code=502, detail="LiveTalk 未返回音色列表。")
    return {"items": [
        {
            "id": voice["id"],
            "name": voice["name"],
            "description": voice.get("description"),
            "sample_url": f"/offline-video/livetalk/voices/{voice['id']}/sample" if voice.get("wav_file") else None,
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
    async with _client(settings) as client:
        audio_id = await _create_audio(client, settings, body.text, body.voice_id)
        async with client.stream("GET", "audio/stream", params={"audio_id": audio_id}) as upstream:
            wav = b"".join([chunk async for chunk in _media_chunks(upstream, settings.video_creation_audio_max_bytes)])
    return Response(wav, media_type="audio/wav")


@router.post("/video")
async def generate_video(
    request: Request,
    avatar_id: str = Form(...),
    avatar_name: str = Form(""),
    title: str = Form(""),
    model: str = Form("musetalk"),
    text: str = Form(""),
    voice_id: UUID | None = Form(None),
    audio_file: UploadFile | None = File(None),
):
    settings = request.app.state.settings
    if model not in VIDEO_MODELS:
        raise HTTPException(status_code=400, detail="LiveTalk 口型模型支持 MuseTalk 和 LatentSync。")
    if audio_file is None and (not text.strip() or len(text) > 1000 or voice_id is None):
        raise HTTPException(status_code=400, detail="请选择音色并输入 1–1000 字的配音文案。")
    if audio_file is not None and audio_file.size is not None and not 0 < audio_file.size <= settings.video_creation_audio_max_bytes:
        raise HTTPException(status_code=413, detail="上传的音频为空或超过大小限制。")

    async with _client(settings) as client:
        live_avatar_id = await _resolve_avatar(client, settings, avatar_id, avatar_name)
        if audio_file is not None:
            filename = audio_file.filename or "audio.wav"
            uploaded = _payload(await client.post("audio/upload", data={
                "model_name": "upload", "message": filename, "voice": "upload",
            }, files={"audio_file": (filename, audio_file.file, audio_file.content_type)}))
            audio_id = _media_id(uploaded, "audio_file")
        else:
            audio_id = await _create_audio(client, settings, text, voice_id)
        video = _payload(await client.post("video/create", json={
            "avatar_id": live_avatar_id, "audio_id": audio_id, "model_name": model, "vformat": "mp4",
        }))
        video_id = _media_id(video, "video_file")

        with TemporaryDirectory(prefix="opentalking-livetalk-") as directory:
            path = Path(directory) / "video.mp4"
            async with client.stream("GET", "video/stream", params={"video_id": video_id}) as upstream:
                async with await anyio.open_file(path, "wb") as output:
                    async for chunk in _media_chunks(upstream, settings.export_max_bytes):
                        await output.write(chunk)
            duration = video.get("duration")
            item = await run_in_threadpool(
                create_video_export_from_file, settings.exports_dir, source=path, mime_type="video/mp4",
                kind="video_creation", title=title, duration_sec=duration if isinstance(duration, (int, float)) else None,
                session_id=None, avatar_id=avatar_id, model=model, max_bytes=settings.export_max_bytes,
            )
    return {**item, "download_url": f"/exports/videos/{item['id']}/download"}
