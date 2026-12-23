from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from apps.api.routes import exports, livetalk

VOICE_ID = "00000000-0000-0000-0000-000000000001"
EMOTION_ID = "00000000-0000-0000-0000-000000000006"
AUDIO_ID = "00000000-0000-0000-0000-000000000002"
AVATAR_ID = "00000000-0000-0000-0000-000000000003"
VIDEO_ID = "00000000-0000-0000-0000-000000000004"
ROUTE = "/offline-video/livetalk"


def _api(monkeypatch, tmp_path, handler, **overrides):
    real_client = httpx.AsyncClient
    monkeypatch.setattr(livetalk.httpx, "AsyncClient", lambda **kwargs: real_client(
        **kwargs, transport=httpx.MockTransport(handler),
    ))
    app = FastAPI()
    settings = dict(
        offline_video_backend="livetalk",
        offline_video_omnirt_endpoint="",
        offline_video_omnirt_tts_url="",
        offline_video_omnirt_dotenv_endpoint="",
        omnirt_endpoint="",
        omnirt_api_key="",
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
def test_voice_list_and_audio_use_livetalk_contract(monkeypatch, tmp_path, speech_options, forwarded_options):
    seen = []

    def upstream(req):
        assert req.headers["authorization"] == "Token test-token"
        route = req.url.path
        seen.append(route)
        if route.endswith("/voice/retrieve"):
            assert req.method == "GET"
            if req.url.params["material_type"] == "emotion":
                return httpx.Response(200, json={"status": "success", "data": {"voices": [
                    {"id": EMOTION_ID, "name": "愉快", "wav_file": "/media/emotion.wav"},
                ]}})
            assert req.url.params["material_type"] == "timbre"
            return httpx.Response(200, json={"status": "success", "data": {"voices": [{"id": VOICE_ID, "name": "主播"}]}})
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
        assert api.get(f"{ROUTE}/voices").json()["items"][0]["id"] == VOICE_ID
        emotion, = api.get(f"{ROUTE}/voices", params={"material_type": "emotion"}).json()["items"]
        assert emotion["id"] == EMOTION_ID and emotion["sample_url"] is None
        audio = api.post(f"{ROUTE}/audio", json={"text": " 测试 ", "voice_id": VOICE_ID, **speech_options})
        assert audio.headers["content-type"] == "audio/wav"
        assert audio.headers["X-LiveTalk-Audio-Id"] == AUDIO_ID
        assert audio.headers["X-LiveTalk-TTS-Model"] == "indextts2_5"
        assert audio.content == b"test-wav"
    assert seen == [f"/digital-human/api/{path}" for path in ("voice/retrieve", "voice/retrieve", "audio/create", "audio/stream")]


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

        generated = api.post(f"{ROUTE}/video", data=form, files={"audio_file": ("source.wav", b"test-wav", "audio/wav")})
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
    with _api(monkeypatch, tmp_path, upstream) as api:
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


def test_voice_sample_reads_the_existing_file_without_synthesizing(monkeypatch, tmp_path):
    seen = []

    def upstream(req):
        seen.append((req.method, req.url.path))
        if req.url.path.endswith("/voice/retrieve"):
            return httpx.Response(200, json={"status": "success", "data": {"voices": [
                {"id": VOICE_ID, "name": "有样本", "wav_file": "/media/voice.mp3"},
                {"id": AUDIO_ID, "name": "无样本", "wav_file": None},
            ]}})
        assert req.url.path == "/digital-human/api/voice/stream"
        assert req.url.params["voice_id"] == VOICE_ID
        return httpx.Response(200, content=b"original-sample", headers={"content-type": "audio/mpeg"})

    with _api(monkeypatch, tmp_path, upstream) as api:
        voices = api.get(f"{ROUTE}/voices").json()["items"]
        assert voices[1]["sample_url"] is None
        sample = api.get(voices[0]["sample_url"])
        assert sample.status_code == 200
        assert sample.headers["content-type"] == "audio/mpeg"
        assert sample.content == b"original-sample"

    assert seen == [("GET", "/digital-human/api/voice/retrieve"), ("GET", "/digital-human/api/voice/stream")]


@pytest.mark.parametrize("avatar_file_field", ["image_file", "video_file"])
def test_avatar_catalog_actions_and_media_use_the_same_livetalk_ids(monkeypatch, tmp_path, avatar_file_field):
    action_id = "00000000-0000-0000-0000-000000000005"
    seen = []

    def upstream(req):
        assert req.method == "GET"
        assert req.headers["authorization"] == "Token test-token"
        endpoint = req.url.path.removeprefix("/digital-human/api/")
        seen.append(endpoint)
        if endpoint == "avatar/retrieve":
            return httpx.Response(200, json={"status": "success", "data": {"avatars": [
                {"id": AVATAR_ID, "name": "主播", avatar_file_field: "/media/avatar.png", "width": 720, "height": 1280},
            ]}})
        if endpoint == "framesequence/retrieve":
            assert dict(req.url.params) == {"avatar_id": AVATAR_ID, "isstatic": "false"}
            return httpx.Response(200, json={"status": "success", "data": {"videos": [
                {"id": action_id, "name": "挥手", "avatar_id": AVATAR_ID, "duration": 3.5, "packed_alpha": True},
                {"id": VOICE_ID, "name": "其他角色的动作", "avatar_id": VIDEO_ID},
            ]}})
        if endpoint == "avatar/stream":
            assert req.url.params["avatar_id"] == AVATAR_ID
            return httpx.Response(200, content=b"portrait", headers={"Content-Type": "image/png"})
        if endpoint in ("avatar/poster", "framesequence/poster"):
            expected = {"avatar_id": AVATAR_ID} if endpoint == "avatar/poster" else {"framesequence_id": action_id}
            assert dict(req.url.params) == expected
            return httpx.Response(200, content=b"poster", headers={
                "Content-Type": "image/png",
                "Cache-Control": "private, max-age=300",
                **({"X-Preview-Alpha-Mode": "straight"} if endpoint == "framesequence/poster" else {}),
            })
        assert endpoint == "framesequence/stream"
        assert req.url.params["framesequence_id"] == action_id
        assert req.headers["Range"] == "bytes=0-2"
        return httpx.Response(206, content=b"act", headers={
            "Content-Type": "video/mp4", "Content-Range": "bytes 0-2/15", "Accept-Ranges": "bytes",
        })

    with _api(monkeypatch, tmp_path, upstream) as api:
        avatar, = api.get(f"{ROUTE}/avatars").json()["items"]
        assert avatar["id"] == AVATAR_ID
        assert [avatar["width"], avatar["height"]] == [720, 1280]

        action, = api.get(f"{ROUTE}/avatars/{avatar['id']}/actions").json()["items"]
        assert (action["id"], action["kind"], action["duration"]) == (action_id, "video", 3.5)
        assert action["packed_alpha"] is True
        for item in (avatar, action):
            poster = api.get(item["poster_url"])
            assert poster.content == b"poster"
            assert poster.headers["content-type"] == "image/png"
            assert poster.headers["cache-control"] == "private, max-age=300"
            if item is action:
                assert poster.headers["X-Preview-Alpha-Mode"] == "straight"
        assert seen == ["avatar/retrieve", "framesequence/retrieve", "avatar/poster", "framesequence/poster"]

        if avatar_file_field == "video_file":
            assert api.get(avatar["preview_url"]).content == b"portrait"
        response = api.get(action["url"], headers={"Range": "bytes=0-2"})
        assert response.status_code == 206
        assert response.headers["content-range"] == "bytes 0-2/15"
        assert response.content == b"act"

    assert seen[-1] == "framesequence/stream"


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
        monkeypatch, tmp_path, upstream, offline_video_backend="omnirt",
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
