from __future__ import annotations

import json
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import av
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr
from sqlalchemy import URL, create_engine, select
from sqlalchemy.orm import Session

from apps.api.database.livetalk import create_livetalk_engine
from apps.api.database.livetalk.models import Audio, Avatar, Base, FrameSequence, Video, Voice
from apps.api.routes import exports, livetalk

VOICE_ID = "00000000-0000-0000-0000-000000000001"
EMOTION_ID = "00000000-0000-0000-0000-000000000006"
AUDIO_ID = "00000000-0000-0000-0000-000000000002"
AVATAR_ID = "00000000-0000-0000-0000-000000000003"
VIDEO_ID = "00000000-0000-0000-0000-000000000004"
ROUTE = "/offline-video/livetalk"


def _api(monkeypatch, tmp_path, handler, *, media_root="", **overrides):
    real_client = httpx.AsyncClient
    monkeypatch.setattr(livetalk.httpx, "AsyncClient", lambda **kwargs: real_client(
        **kwargs, transport=httpx.MockTransport(handler),
    ))
    app = FastAPI()
    settings = dict(
        offline_video_catalog_source="local",
        offline_video_backend="livetalk",
        offline_video_omnirt_endpoint="",
        offline_video_omnirt_tts_url="",
        offline_video_omnirt_dotenv_endpoint="",
        omnirt_endpoint="",
        omnirt_api_key="",
        livetalk_sqlite_path=tmp_path / "db.sqlite3",
        livetalk_media_root=media_root,
        livetalk_base_url="http://livetalk.test",
        livetalk_api_token=SecretStr("test-token"),
        livetalk_tts_model="indextts2_5",
        livetalk_avatar_ids={},
        exports_dir=str(tmp_path),
        video_creation_audio_max_bytes=4096,
        export_max_bytes=4096,
    )
    app.state.settings = SimpleNamespace(**(settings | overrides))
    app.include_router(livetalk.router)
    app.include_router(exports.router)
    return TestClient(app)


def _seed_catalog(tmp_path, *records):
    engine = create_engine(URL.create("sqlite+pysqlite", database=str(tmp_path / "db.sqlite3")))
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as session, session.begin():
            session.add_all(records)
    finally:
        engine.dispose()


@pytest.mark.parametrize(("speech_options", "forwarded_options"), [
    ({}, {"duration_factor": 1.0, "emo_alpha": 1.0}),
    (
        {"duration_factor": 0.5, "emo_alpha": 0.0, "emo_prompt_id": EMOTION_ID},
        {"duration_factor": 0.5, "emo_alpha": 0.0, "emo_prompt_id": EMOTION_ID},
    ),
    (
        {"duration_factor": 2.0, "emo_alpha": 0.75, "emo_prompt_id": ""},
        {"duration_factor": 2.0, "emo_alpha": 0.75},
    ),
])
def test_audio_generation_uses_livetalk_contract(monkeypatch, tmp_path, speech_options, forwarded_options):
    seen = []

    def upstream(req):
        assert req.headers["authorization"] == "Token test-token"
        route = req.url.path
        seen.append(route)
        if route.endswith("/audio/create"):
            assert req.method == "POST"
            assert json.loads(req.content) == {
                "voice_id": VOICE_ID, "message": "测试", "model_name": "indextts2_5", **forwarded_options,
            }
            return httpx.Response(200, json={"id": AUDIO_ID, "audio_file": "/media/audio.wav"})
        assert route.endswith("/audio/stream")
        assert req.url.params["audio_id"] == AUDIO_ID
        return httpx.Response(200, content=b"test-wav", headers={"content-type": "video/mp4"})

    with _api(monkeypatch, tmp_path, upstream) as api:
        audio = api.post(f"{ROUTE}/audio", json={"text": " 测试 ", "voice_id": VOICE_ID, **speech_options})
        assert audio.headers["content-type"] == "audio/wav"
        assert audio.headers["X-LiveTalk-Audio-Id"] == AUDIO_ID
        assert audio.headers["X-LiveTalk-TTS-Model"] == "indextts2_5"
        assert audio.content == b"test-wav"
    assert seen == [f"/digital-human/api/{path}" for path in ("audio/create", "audio/stream")]


@pytest.mark.parametrize("invalid_option", [
    {"duration_factor": 0.49}, {"duration_factor": 2.01},
    {"emo_alpha": -0.01}, {"emo_alpha": 1.01}, {"emo_prompt_id": "invalid-id"},
])
def test_audio_rejects_invalid_speech_options_before_calling_livetalk(monkeypatch, tmp_path, invalid_option):
    def upstream(_req):
        pytest.fail("Invalid settings should not reach LiveTalk")

    with _api(monkeypatch, tmp_path, upstream) as api:
        response = api.post(f"{ROUTE}/audio", json={"text": "测试", "voice_id": VOICE_ID, **invalid_option})
        assert response.status_code == 422


@pytest.mark.parametrize(("script_fields", "fps", "vformat", "mime_type"), [
    ((), None, None, "video/mp4"),
    (("vscript",), None, None, "video/mp4"),
    (("timeline",), None, None, "video/mp4"),
    (("timeline",), 24, "mp4", "video/mp4"),
    (("timeline",), 30, "mov", "video/quicktime"),
    (("vscript", "timeline"), 50, "mkv", "video/x-matroska"),
])
def test_video_uses_livetalk_audio_id_and_saves_local_export(
    monkeypatch, tmp_path, script_fields, fps, vformat, mime_type,
):
    seen = []
    output_format = vformat or "mp4"
    video_content = f"test-{output_format}".encode()
    message = "第一段。\n第二段。"
    vscript = json.dumps([{"id": "action-1", "startTime": 0, "duration": 3}])
    timeline = json.dumps({
        "version": 1, "resolution": {"width": 720, "height": 1280}, "aspect_ratio": "9:16",
        "time_unit": "seconds", "duration": 3,
        **({"fps": fps} if fps is not None else {}),
        "clips": [{
            "id": "clip-1", "kind": "audio", "track": 2, "start": 0, "duration": 3,
            "source_start": 1, "source_end": 2.5, "playback_rate": 0.5,
            "source": {"id": "source-1", "origin": "narration", "name": "配音", "duration": 4},
        }],
    }, ensure_ascii=False)
    scripts = {"vscript": vscript, "timeline": timeline}
    submitted_scripts = {field: scripts[field] for field in script_fields}

    def upstream(req):
        route = req.url.path.removeprefix("/digital-human/api/")
        seen.append(route)
        if route == "avatar/retrieve":
            return httpx.Response(200, json={"status": "success", "data": {"avatars": [{"id": AVATAR_ID, "name": "主播"}]}})
        if route == "audio/upload":
            assert b'name="audio_file"; filename="source.wav"' in req.content
            assert f'name="message"\r\n\r\n{message}\r\n'.encode() in req.content
            assert f'name="voice"\r\n\r\n{VOICE_ID}\r\n'.encode() in req.content
            return httpx.Response(200, json={"status": "success", "data": {"id": AUDIO_ID, "audio_file": "/media/audio.wav"}})
        if route == "video/create":
            assert json.loads(req.content) == {
                "avatar_id": AVATAR_ID, "audio_id": AUDIO_ID, "model_name": "musetalk", "vformat": output_format,
                **submitted_scripts,
                **({"fps": fps if fps is not None else 24} if "timeline" in script_fields else {}),
            }
            return httpx.Response(200, json={"status": "success", "data": {"id": VIDEO_ID, "video_file": f"/media/video.{output_format}", "duration": 3}})
        assert route == "video/stream"
        assert req.url.params["video_id"] == VIDEO_ID
        return httpx.Response(200, content=video_content, headers={"content-type": "video/mp4"})

    with _api(monkeypatch, tmp_path, upstream) as api:
        form = {
            "avatar_id": "local-avatar", "avatar_name": "主播", "title": "样片",
            "message": message, "voice": VOICE_ID,
            **submitted_scripts,
        }
        if vformat is not None:
            form["vformat"] = vformat
        no_audio = api.post(f"{ROUTE}/video", data={**form, "text": "测试", "voice_id": VOICE_ID})
        assert no_audio.status_code == 400
        assert "请先生成或导入音频" in no_audio.json()["detail"]
        assert not seen

        generated = api.post(
            f"{ROUTE}/video", params={"source": "livetalk"}, data=form,
            files={"audio_file": ("source.wav", b"test-wav", "audio/wav")},
        )
        assert generated.status_code == 200, generated.text
        item = generated.json()
        assert item["avatar_id"] == "local-avatar"
        assert item["duration_sec"] == 3
        assert item["kind"] == "video_creation"
        assert item["mime_type"] == mime_type
        assert Path(item["path"]).name == f"recording.{output_format}"
        downloaded = api.get(item["download_url"])
        assert downloaded.content == video_content
        assert downloaded.headers["content-type"] == mime_type
        assert f"{item['id']}.{output_format}" in downloaded.headers["content-disposition"]
        assert api.get(f"/exports/videos/{item['id']}/project").status_code == 404

    assert seen == ["avatar/retrieve", "audio/upload", "video/create", "video/stream"]


@pytest.mark.parametrize(("form_fields", "status_code"), [
    ({"timeline": json.dumps({"version": 1, "fps": 60, "clips": []})}, 400),
    ({"vformat": "avi"}, 422),
])
def test_video_rejects_unsupported_output_settings_before_upload(
    monkeypatch, tmp_path, form_fields, status_code,
):
    def upstream(_request):
        pytest.fail("Unsupported output settings should not reach LiveTalk")

    with _api(monkeypatch, tmp_path, upstream) as api:
        response = api.post(
            f"{ROUTE}/video",
            data={"avatar_id": AVATAR_ID, **form_fields},
            files={"audio_file": ("mixed.wav", b"audio", "audio/wav")},
        )
    assert response.status_code == status_code


def test_export_project_restores_settings_and_the_original_audio(monkeypatch, tmp_path):
    requests = []

    def upstream(request):
        route = request.url.path.removeprefix("/digital-human/api/")
        requests.append(route)
        data = {
            "avatar/retrieve": {"avatars": [{"id": AVATAR_ID, "name": "主播"}]},
            "audio/upload": {"id": AUDIO_ID, "audio_file": "/mixed.wav"},
            "video/create": {"id": VIDEO_ID, "video_file": "/video.mkv"},
        }
        if route == "video/stream":
            return httpx.Response(200, content=b"mkv")
        return httpx.Response(200, json={"status": "success", "data": data[route]})

    clip = {"id": "clip", "origin": "narration", "mediaKey": "0", "start": 2, "sourceStart": 1, "playbackRate": 1.5}
    project = {
        "version": 1, "avatar": {"id": AVATAR_ID, "name": "主播"},
        "output": {"aspectRatio": "9:16", "resolution": 720},
        "composition": {"backgroundId": "background", "avatarAdjust": {"x": 10, "y": 0, "scale": 1}},
        "blocks": [{"id": "text", "text": "原始文案", "duration_factor": 1.1, "emo_alpha": 0.4}],
        "timeline": {"clips": [clip], "imports": [], "track": 0, "locked": [1]},
    }
    form = {
        "avatar_id": AVATAR_ID, "title": "初版", "voice": VOICE_ID, "project": json.dumps(project),
        "vformat": "mkv",
        "timeline": json.dumps({"version": 1, "clips": [], "fps": 50}),
    }
    mix = ("audio_file", ("mixed.wav", b"mixed", "audio/wav"))
    source = ("project_media", ("0", b"original", "audio/wav"))
    with _api(monkeypatch, tmp_path, upstream, offline_video_catalog_source="livetalk") as api:
        missing = api.post(f"{ROUTE}/video", data=form, files=[mix])
        assert missing.status_code == 400
        assert requests == []

        generated = api.post(f"{ROUTE}/video", data=form, files=[mix, source])
        assert generated.status_code == 200, generated.text
        item = generated.json()
        assert item["has_project"] is True
        export_dir = Path(item["path"]).parent
        assert (export_dir / "recording.mkv").read_bytes() == b"mkv"
        saved = json.loads((export_dir / "project.json").read_text(encoding="utf-8"))
        assert saved["timeline"]["clips"] == [clip]
        assert saved["blocks"] == project["blocks"]
        assert saved["composition"] == project["composition"]
        assert saved["output"] == {**project["output"], "fps": 50, "format": "mkv"}
        assert saved["voiceId"] == VOICE_ID
        assert (export_dir / "project-media" / "0").read_bytes() == b"original"
        assert api.get("/exports/videos").json()["items"][0]["has_project"] is True
        url = f"/exports/videos/{item['id']}/project"
        assert api.get(url).json() == {"video": item, "project": saved}
        assert api.get(f"{url}/media/0").content == b"original"
        assert api.get(f"{url}/media/1").status_code == 404


def test_livetalk_error_envelope_is_not_treated_as_success(monkeypatch, tmp_path):
    def upstream(_req):
        return httpx.Response(200, json={"status": "full", "message": "queue full"})

    with _api(monkeypatch, tmp_path, upstream) as api:
        response = api.post(f"{ROUTE}/audio", json={"text": "测试", "voice_id": VOICE_ID})
        assert response.status_code == 502
        assert "queue full" in response.json()["detail"]


def _unexpected_upstream(_request):
    pytest.fail("Local asset requests should not contact LiveTalk")


def test_voice_catalog_filters_timbres_and_emotions_and_serves_local_samples(monkeypatch, tmp_path):
    media_root = tmp_path / "media"
    media_root.mkdir()
    (media_root / "voice.mp3").write_bytes(b"original-sample")
    _seed_catalog(
        tmp_path,
        Voice(id=UUID(VOICE_ID), name="有样本", wav_file="voice.mp3"),
        Voice(id=UUID(AUDIO_ID), name="无样本"),
        Voice(id=UUID(EMOTION_ID), name="愉快", material_type="emotion", wav_file="voice.mp3"),
        Voice(id=UUID(VIDEO_ID), name="已删除", status=0, wav_file="voice.mp3"),
    )

    with _api(monkeypatch, tmp_path, _unexpected_upstream, media_root=str(media_root)) as api:
        timbres = {row["id"]: row for row in api.get(f"{ROUTE}/voices").json()["items"]}
        assert timbres.keys() == {VOICE_ID, AUDIO_ID}
        assert timbres[AUDIO_ID]["sample_url"] is None
        emotion, = api.get(f"{ROUTE}/voices", params={"material_type": "emotion"}).json()["items"]
        assert emotion["id"] == EMOTION_ID and emotion["sample_url"] is None

        sample = api.get(timbres[VOICE_ID]["sample_url"])
        assert sample.status_code == 200
        assert sample.headers["content-type"] == "audio/mpeg"
        assert sample.content == b"original-sample"

        for unavailable_id in (AUDIO_ID, EMOTION_ID, VIDEO_ID):
            assert api.get(f"{ROUTE}/voices/{unavailable_id}/sample").status_code == 404


def test_avatar_catalog_reads_active_sqlite_rows_newest_first(monkeypatch, tmp_path):
    def upstream(_request):
        pytest.fail("The local avatar catalog should not contact LiveTalk")

    _seed_catalog(
        tmp_path,
        Avatar(
            id=UUID(AVATAR_ID),
            name="主播",
            width=720,
            height=1280,
            video_file="avatars/host.png",
            created_time=datetime(2026, 12, 15, tzinfo=timezone.utc),
        ),
        Avatar(name="已删除", status=0, created_time=datetime(2026, 12, 17, tzinfo=timezone.utc)),
        Avatar(id=UUID(VIDEO_ID), name="新形象", created_time=datetime(2026, 12, 16, tzinfo=timezone.utc)),
    )
    with _api(monkeypatch, tmp_path, upstream) as api:
        response = api.get(f"{ROUTE}/avatars")
    assert response.status_code == 200
    assert response.json() == {
        "video_models": ["musetalk", "latentsync"],
        "items": [
            {
                "id": VIDEO_ID,
                "name": "新形象",
                "width": None,
                "height": None,
                "preview_url": None,
                "poster_url": None,
            },
            {
                "id": AVATAR_ID,
                "name": "主播",
                "width": 720,
                "height": 1280,
                "preview_url": f"{ROUTE}/avatars/{AVATAR_ID}/preview",
                "poster_url": f"{ROUTE}/avatars/{AVATAR_ID}/poster",
            },
        ]
    }


def test_avatar_catalog_reports_missing_database_and_accepts_empty_catalog(monkeypatch, tmp_path):
    def upstream(_request):
        pytest.fail("The local avatar catalog should not contact LiveTalk")

    with _api(monkeypatch, tmp_path, upstream) as api:
        missing = api.get(f"{ROUTE}/avatars")
        assert missing.status_code == 503
        assert "OPENTALKING_LIVETALK_SQLITE_PATH" in missing.json()["detail"]
        assert not (tmp_path / "db.sqlite3").exists()

        _seed_catalog(tmp_path)
        empty = api.get(f"{ROUTE}/avatars")
        assert empty.status_code == 200
        assert empty.json() == {"items": [], "video_models": ["musetalk", "latentsync"]}


def _write_mp4(path: Path, image: Image.Image) -> None:
    with av.open(str(path), mode="w") as container:
        stream = container.add_stream("mpeg4", rate=2)
        stream.width, stream.height = image.size
        stream.pix_fmt = "yuv420p"
        for _ in range(2):
            for packet in stream.encode(av.VideoFrame.from_image(image)):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)


def test_local_avatar_and_action_previews_preserve_range_and_alpha(monkeypatch, tmp_path):
    action_id = "00000000-0000-0000-0000-000000000005"
    avatar_file = tmp_path / "头像.png"
    Image.new("RGBA", (24, 32), (200, 0, 0, 128)).save(avatar_file)
    original = Image.new("RGB", (16, 16), (255, 0, 0))
    _write_mp4(tmp_path / "original.mp4", original)
    packed = Image.new("RGB", (32, 16), (128, 128, 128))
    packed.paste(original, (0, 0))
    preview_file = tmp_path / "preview.mp4"
    _write_mp4(preview_file, packed)
    _seed_catalog(
        tmp_path,
        Avatar(id=UUID(AVATAR_ID), name="主播", video_file=avatar_file.name),
        Avatar(id=UUID(VIDEO_ID), name="其他角色"),
        FrameSequence(
            id=UUID(action_id), avatar_id=UUID(AVATAR_ID), name="挥手",
            video_file="original.mp4", video_mp4=preview_file.name,
        ),
        FrameSequence(avatar_id=UUID(AVATAR_ID), name="静态", isstatic=True),
        FrameSequence(avatar_id=UUID(AVATAR_ID), name="已删除", status=0),
        FrameSequence(avatar_id=UUID(VIDEO_ID), name="其他角色的动作"),
    )

    with _api(monkeypatch, tmp_path, _unexpected_upstream) as api:
        avatars = {row["id"]: row for row in api.get(f"{ROUTE}/avatars").json()["items"]}
        avatar = avatars[AVATAR_ID]
        assert api.get(avatar["preview_url"]).content == avatar_file.read_bytes()
        avatar_poster = api.get(avatar["poster_url"])
        assert avatar_poster.headers["content-type"] == "image/png"
        with Image.open(BytesIO(avatar_poster.content)) as image:
            assert image.getpixel((0, 0))[3] == 128

        action, = api.get(f"{ROUTE}/avatars/{AVATAR_ID}/actions").json()["items"]
        assert (action["id"], action["kind"], action["duration"]) == (action_id, "video", 1.0)
        assert action["packed_alpha"] is True
        poster = api.get(action["poster_url"])
        assert poster.headers["content-type"] == "image/png"
        assert poster.headers["cache-control"] == "private, max-age=300"
        assert poster.headers["X-Preview-Alpha-Mode"] == "straight"
        with Image.open(BytesIO(poster.content)) as image:
            assert image.size == original.size
            assert 110 <= image.getpixel((0, 0))[3] <= 145

        file_bytes = preview_file.read_bytes()
        response = api.get(action["url"], headers={"Range": "bytes=0-2"})
        assert response.status_code == 206
        assert response.headers["content-range"] == f"bytes 0-2/{len(file_bytes)}"
        assert response.content == file_bytes[:3]
        assert api.get(action["url"], headers={"Range": f"bytes={len(file_bytes)}-"}).status_code == 416


def test_missing_and_outside_media_are_not_served(monkeypatch, tmp_path):
    media_root = tmp_path / "media"
    media_root.mkdir()
    Image.new("RGB", (16, 16)).save(tmp_path / "outside.png")
    (media_root / "escape.png").symlink_to(tmp_path / "outside.png")
    _seed_catalog(
        tmp_path,
        Avatar(id=UUID(AVATAR_ID), video_file="escape.png"),
        Avatar(id=UUID(VIDEO_ID), video_file="missing.png"),
    )
    with _api(monkeypatch, tmp_path, _unexpected_upstream, media_root=str(media_root)) as api:
        for avatar_id in (AVATAR_ID, VIDEO_ID):
            for endpoint in ("preview", "poster"):
                assert api.get(f"{ROUTE}/avatars/{avatar_id}/{endpoint}").status_code == 404


@pytest.mark.parametrize("split_tts", [False, True])
def test_offline_omnirt_synthesizes_wav_then_renders_registered_mix(monkeypatch, tmp_path, split_tts):
    from io import BytesIO
    from uuid import UUID
    import wave

    buffer = BytesIO()
    with wave.open(buffer, "wb") as speech:
        speech.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        speech.writeframes(b"\x00\x01" * 160)
    wav = buffer.getvalue()

    seen = []
    tts_host = "tts.test" if split_tts else "omnirt.test"
    tts_path = "/v1/text2audio/indextts" if split_tts else "/gateway/v1/text2audio/indextts"
    timeline = json.dumps({"version": 1, "fps": 30, "duration": 1.25, "clips": []})
    vscript = json.dumps([{"id": AVATAR_ID, "startTime": 0, "duration": 1}])
    video_prefix = "/gateway/v1/audio2video/latentsync"
    video_content = b"rendered-video"

    def upstream(req):
        host, route = req.url.host, req.url.path
        seen.append((host, route))
        if host == "livetalk.test":
            assert req.headers["authorization"] == "Token test-token"
            if route == "/digital-human/api/avatar/retrieve":
                return httpx.Response(200, json={"data": {"avatars": [{"id": AVATAR_ID, "name": "主播"}]}})
            assert route == "/digital-human/api/audio/upload"
            assert wav in req.content
            return httpx.Response(200, json={"data": {"id": AUDIO_ID, "audio_file": "/mixed.wav"}})

        assert req.headers["authorization"] == "Bearer omnirt-key"
        if route == tts_path:
            assert host == tts_host and req.method == "POST"
            assert req.url.params["outformat"] == "raw"
            assert json.loads(req.content) == {
                "message": "测试", "model_name": "indextts", "voice_id": VOICE_ID, "duration_factor": 0.8,
                "emo_alpha": 0.4, "emo_prompt_id": EMOTION_ID,
            }
            return httpx.Response(200, content=wav, headers={"content-type": "audio/wav"})

        assert host == "omnirt.test"
        if route == video_prefix:
            assert json.loads(req.content) == {
                "avatar_id": AVATAR_ID, "audio_id": AUDIO_ID, "model_name": "latentsync",
                "vformat": "mov", "timeline": timeline, "fps": 30, "vscript": vscript,
            }
            return httpx.Response(200, json={"status": "success", "data": {
                "id": VIDEO_ID, "video_file": f"/v1/audio2video/latentsync/stream?video_id={VIDEO_ID}", "duration": 1.25,
            }})
        assert route == f"{video_prefix}/stream" and req.method == "GET"
        assert req.url.params["video_id"] == VIDEO_ID
        return httpx.Response(200, content=video_content, headers={"content-type": "video/quicktime"})

    with _api(
        monkeypatch, tmp_path, upstream, offline_video_backend="omnirt", offline_video_catalog_source="livetalk",
        omnirt_endpoint="http://omnirt.test/gateway", omnirt_api_key="omnirt-key",
        offline_video_omnirt_tts_url=f"http://{tts_host}{tts_path}" if split_tts else "",
    ) as api:
        catalog = api.get(f"{ROUTE}/avatars")
        assert catalog.json()["video_models"] == ["latentsync"]
        assert catalog.json()["items"][0]["id"] == AVATAR_ID
        speech = api.post(f"{ROUTE}/audio", json={
            "text": " 测试 ", "voice_id": VOICE_ID, "duration_factor": 0.8, "emo_alpha": 0.4, "emo_prompt_id": EMOTION_ID,
        })
        assert speech.status_code == 200, speech.text
        assert speech.headers["content-type"] == "audio/wav"
        assert speech.headers["X-Offline-TTS-Model"] == "indextts"
        assert UUID(speech.headers["X-Offline-Audio-Id"]).version == 4
        assert speech.content == wav
        assert api.post(f"{ROUTE}/video", data={"avatar_id": AVATAR_ID, "model": "musetalk"}).status_code == 400

        generated = api.post(
            f"{ROUTE}/video",
            data={"avatar_id": AVATAR_ID, "timeline": timeline, "vscript": vscript, "vformat": "mov"},
            files={"audio_file": ("mixed.wav", speech.content, "audio/wav")},
        )
        assert generated.status_code == 200, generated.text
        item = generated.json()
        assert item["model"] == "latentsync"
        assert item["duration_sec"] == 1.25
        assert item["mime_type"] == "video/quicktime"
        assert api.get(item["download_url"]).content == video_content

    assert seen == [
        ("livetalk.test", "/digital-human/api/avatar/retrieve"),
        (tts_host, tts_path),
        ("livetalk.test", "/digital-human/api/avatar/retrieve"),
        ("livetalk.test", "/digital-human/api/audio/upload"),
        ("omnirt.test", video_prefix),
        ("omnirt.test", f"{video_prefix}/stream"),
    ]


def test_omnirt_invalid_wav_does_not_fall_back_to_livetalk(monkeypatch, tmp_path):
    def upstream(req):
        assert req.url.host == "omnirt.test"
        return httpx.Response(200, content=b"RIFF\x04\x00\x00\x00WAVE", headers={"content-type": "audio/wav"})

    with _api(
        monkeypatch, tmp_path, upstream, offline_video_backend="omnirt", omnirt_endpoint="http://omnirt.test",
    ) as api:
        audio = api.post(f"{ROUTE}/audio", json={"text": "测试", "voice_id": VOICE_ID})
    assert audio.status_code == 502
    assert "OmniRT IndexTTS" in audio.json()["detail"]


@pytest.mark.parametrize("backend", ["omnirt", "livetalk"])
def test_local_video_registers_and_reads_the_mix_without_livetalk_upload(monkeypatch, tmp_path, backend):
    _seed_catalog(tmp_path, Avatar(id=UUID(AVATAR_ID)), Voice(id=UUID(VOICE_ID), name="音色"))
    media_root = tmp_path / "media"
    database = tmp_path / "db.sqlite3"
    engine = create_livetalk_engine(database)
    video_path = f"videos/{VIDEO_ID}/existing.mov"
    timeline = json.dumps({"version": 1, "fps": 30, "clips": []})
    requests = []
    create_path = "/v1/audio2video/latentsync" if backend == "omnirt" else "/digital-human/api/video/create"
    stream_path = "/v1/audio2video/latentsync/stream" if backend == "omnirt" else "/digital-human/api/video/stream"

    def upstream(req):
        requests.append(req.url.path)
        if req.url.path == create_path:
            assert req.url.host == ("omnirt.test" if backend == "omnirt" else "livetalk.test")
            payload = json.loads(req.content)
            audio_id = UUID(payload["audio_id"])
            assert payload == {
                "audio_id": str(audio_id), "avatar_id": AVATAR_ID, "model_name": "latentsync",
                "vformat": "mov", "timeline": timeline, "fps": 30,
            }
            with Session(engine) as session, session.begin():
                audio = session.get(Audio, audio_id)
                assert audio.voice_id == UUID(VOICE_ID)
                assert audio.model_name == "upload" and audio.message == "时间线混音"
                assert (media_root / audio.audio_file).read_bytes() == b"mixed-wav"
                if backend == "livetalk":
                    path = media_root / video_path
                    path.parent.mkdir(parents=True)
                    path.write_bytes(b"rendered-video")
                    session.add(Video(
                        id=UUID(VIDEO_ID), avatar_id=UUID(AVATAR_ID), audio_file_id=audio_id,
                        video_format="mov", model_name="latentsync", timeline=timeline,
                        video_file=video_path, process_status="success",
                    ))
            return httpx.Response(200, json={"data": {"id": VIDEO_ID, "video_file": video_path, "duration": 1}})
        assert req.url.path == stream_path and req.url.params["video_id"] == VIDEO_ID
        return httpx.Response(200, content=b"rendered-video", headers={"content-type": "video/quicktime"})

    with _api(
        monkeypatch, tmp_path, upstream, offline_video_backend=backend,
        offline_video_catalog_source="livetalk" if backend == "livetalk" else "local",
        offline_video_omnirt_endpoint="http://omnirt.test", media_root=str(media_root),
        livetalk_base_url="" if backend == "omnirt" else "http://livetalk.test",
    ) as api:
        response = api.post(
            f"{ROUTE}/video", params={"source": "local"} if backend == "livetalk" else None,
            data={"avatar_id": AVATAR_ID, "voice": VOICE_ID, "timeline": timeline,
                  "model": "latentsync", "vformat": "mov", "message": "时间线混音"},
            files={"audio_file": ("mixed.wav", b"mixed-wav", "audio/wav")},
        )
        assert response.status_code == 200, response.text
        export = response.json()
        assert export["video_id"] == VIDEO_ID
        audio, = api.get(f"{ROUTE}/audios").json()["items"]
        assert audio["id"] == export["audio_id"] and audio["voice_id"] == VOICE_ID
        ranged = api.get(audio["media_url"], headers={"Range": "bytes=0-4"})
        assert ranged.status_code == 206 and ranged.content == b"mixed"
        video, = api.get(f"{ROUTE}/videos").json()["items"]
        assert video["id"] == VIDEO_ID and video["audio_id"] == audio["id"]
        assert video["timeline"] == timeline and video["process_status"] == "success"
        assert api.get(video["media_url"]).content == b"rendered-video"
        assert api.get(export["download_url"]).content == b"rendered-video"

    with Session(engine) as session:
        video, = session.scalars(select(Video)).all()
        if backend == "livetalk":
            assert video.video_file == video_path
        assert (media_root / video.video_file).read_bytes() == b"rendered-video"
    engine.dispose()
    assert requests == [create_path, stream_path]


def test_local_video_cleans_incomplete_export_when_video_insert_fails(monkeypatch, tmp_path):
    _seed_catalog(tmp_path, Avatar(id=UUID(AVATAR_ID)))
    media_root = tmp_path / "media"
    engine = create_livetalk_engine(tmp_path / "db.sqlite3")
    with engine.begin() as connection:
        connection.exec_driver_sql("""
            CREATE TRIGGER deny_video_insert BEFORE INSERT ON digital_human_video
            BEGIN SELECT RAISE(ABORT, 'write failure'); END
        """)
    engine.dispose()

    def upstream(req):
        assert req.url.host == "omnirt.test"
        if req.method == "POST":
            return httpx.Response(200, json={"id": VIDEO_ID, "video_file": "/rendered.mp4"})
        return httpx.Response(200, content=b"video", headers={"content-type": "video/mp4"})

    with _api(
        monkeypatch, tmp_path, upstream, offline_video_backend="omnirt",
        offline_video_omnirt_endpoint="http://omnirt.test", media_root=str(media_root),
    ) as api:
        response = api.post(
            f"{ROUTE}/video", data={"avatar_id": AVATAR_ID},
            files={"audio_file": ("mixed.wav", b"mixed-wav", "audio/wav")},
        )
        assert response.status_code == 503
        assert api.get(f"{ROUTE}/videos").json()["items"] == []
        assert api.get("/exports/videos").json()["items"] == []
        assert not (media_root / "videos" / VIDEO_ID).exists()
        audio, = api.get(f"{ROUTE}/audios").json()["items"]
        assert api.get(audio["media_url"]).content == b"mixed-wav"


@pytest.mark.parametrize(("default_source", "remote_query"), [("local", "?source=livetalk"), ("livetalk", "")])
def test_remote_material_lists_and_media_can_be_used_alongside_sqlite(
    monkeypatch, tmp_path, default_source, remote_query,
):
    action_id = "00000000-0000-0000-0000-000000000005"
    local_id = UUID(AUDIO_ID)
    (tmp_path / "local.png").write_bytes(b"local-image")
    _seed_catalog(tmp_path, Avatar(id=local_id, name="本地形象", video_file="local.png"))
    calls = []

    def upstream(req):
        assert req.headers["authorization"] == "Token test-token"
        assert req.method == "GET"
        path = req.url.path.removeprefix("/digital-human/api/")
        calls.append(path)
        if path == "avatar/retrieve":
            return httpx.Response(200, json={"status": "success", "data": {"avatars": [
                {"id": AVATAR_ID, "name": "远程主播", "width": 720, "height": 1280, "video_file": "/storage/avatar.mp4"},
            ]}})
        if path == "framesequence/retrieve":
            assert dict(req.url.params) == {"avatar_id": AVATAR_ID, "isstatic": "false"}
            return httpx.Response(200, json={"status": "success", "data": {"videos": [
                {"id": action_id, "name": "挥手", "avatar_id": AVATAR_ID, "duration": 2.5, "packed_alpha": True},
                {"id": VIDEO_ID, "name": "其他形象动作", "avatar_id": AUDIO_ID},
            ]}})
        if path == "voice/retrieve":
            material_type = req.url.params["material_type"]
            assert material_type in {"timbre", "emotion"}
            material = (
                {"id": VOICE_ID, "name": "远程音色", "description": "介绍", "wav_file": "/storage/voice.mp3"}
                if material_type == "timbre"
                else {"id": EMOTION_ID, "name": "远程情绪", "wav_file": "/storage/emotion.wav"}
            )
            return httpx.Response(200, json={"status": "success", "data": {"voices": [material]}})
        if path in {"avatar/stream", "avatar/poster"}:
            assert dict(req.url.params) == {"avatar_id": AVATAR_ID}
            return httpx.Response(200, content=b"avatar", headers={
                "content-type": "image/png" if path.endswith("poster") else "video/mp4",
            })
        if path == "voice/stream":
            assert dict(req.url.params) == {"voice_id": VOICE_ID}
            return httpx.Response(200, content=b"sample", headers={"content-type": "audio/mpeg"})
        assert dict(req.url.params) == {"framesequence_id": action_id}
        if path == "framesequence/poster":
            return httpx.Response(200, content=b"poster", headers={
                "content-type": "image/png", "X-Preview-Alpha-Mode": "straight",
            })
        assert path == "framesequence/stream"
        assert req.headers["range"] == "bytes=0-2"
        return httpx.Response(206, content=b"vid", headers={
            "content-type": "video/mp4", "content-range": "bytes 0-2/100", "accept-ranges": "bytes",
        })

    with _api(monkeypatch, tmp_path, upstream, offline_video_catalog_source=default_source) as api:
        local_query = "" if default_source == "local" else "?source=local"
        local, = api.get(f"{ROUTE}/avatars{local_query}").json()["items"]
        assert local["name"] == "本地形象"
        assert api.get(local["preview_url"]).content == b"local-image"
        assert calls == []

        avatars = api.get(f"{ROUTE}/avatars{remote_query}").json()
        avatar, = avatars["items"]
        assert avatar["id"] == AVATAR_ID and avatar["width"] == 720
        assert avatars["video_models"] == ["musetalk", "latentsync"]
        assert avatar["poster_url"].endswith("?source=livetalk")
        assert api.get(avatar["poster_url"]).headers["content-type"] == "image/png"
        assert api.get(avatar["preview_url"]).content == b"avatar"

        action, = api.get(f"{ROUTE}/avatars/{AVATAR_ID}/actions{remote_query}").json()["items"]
        assert (action["id"], action["kind"], action["duration"], action["packed_alpha"]) == (action_id, "video", 2.5, True)
        poster = api.get(action["poster_url"])
        assert poster.headers["X-Preview-Alpha-Mode"] == "straight"
        assert poster.content == b"poster"
        preview = api.get(action["url"], headers={"Range": "bytes=0-2"})
        assert (preview.status_code, preview.content) == (206, b"vid")
        assert preview.headers["content-range"] == "bytes 0-2/100"

        params = {"source": "livetalk"} if remote_query else {}
        voice, = api.get(f"{ROUTE}/voices", params=params).json()["items"]
        assert voice["description"] == "介绍"
        assert api.get(voice["sample_url"]).headers["content-type"] == "audio/mpeg"
        emotion, = api.get(f"{ROUTE}/voices", params={**params, "material_type": "emotion"}).json()["items"]
        assert emotion["id"] == EMOTION_ID and emotion["sample_url"] is None

    assert calls == [
        "avatar/retrieve", "avatar/poster", "avatar/stream", "framesequence/retrieve",
        "framesequence/poster", "framesequence/stream", "voice/retrieve", "voice/stream", "voice/retrieve",
    ]


def test_remote_catalog_reports_upstream_error_without_switching_source(monkeypatch, tmp_path):
    _seed_catalog(tmp_path, Avatar(name="本地形象"))

    def upstream(req):
        assert req.url.path == "/digital-human/api/avatar/retrieve"
        return httpx.Response(503, json={"status": "error", "message": "catalog unavailable"})

    with _api(monkeypatch, tmp_path, upstream, offline_video_catalog_source="livetalk") as api:
        remote = api.get(f"{ROUTE}/avatars")
        assert remote.status_code == 502
        assert "catalog unavailable" in remote.json()["detail"]
        assert api.get(f"{ROUTE}/avatars?source=local").json()["items"][0]["name"] == "本地形象"
