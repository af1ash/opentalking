import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, select
from sqlalchemy.orm import Session

from apps.api.core.config import Settings
from apps.api.database.livetalk.admin import mount_livetalk_admin
from apps.api.database.livetalk.models import Audio, Avatar, Base, FrameSequence, Video, Voice


@pytest.fixture
def admin_catalog(tmp_path):
    database_path = tmp_path / "catalog.sqlite3"
    engine = create_engine(URL.create("sqlite+pysqlite", database=str(database_path)))
    with engine.begin() as connection:
        Base.metadata.create_all(connection)
    with Session(engine, expire_on_commit=False) as session, session.begin():
        avatar = Avatar(name="Local Avatar", video_file="avatar.mp4")
        session.add_all(
            [
                avatar,
                FrameSequence(name="Local Action", avatar=avatar),
                Voice(name="Local Timbre"),
                Voice(name="Local Emotion", material_type="emotion"),
            ]
        )
    settings = Settings(
        _env_file=None,
        livetalk_sqlite_path=str(database_path),
        livetalk_admin_password="example-test-password",
        livetalk_admin_secret_key="example-test-session-key",
    )
    app = FastAPI()
    mount_livetalk_admin(app, settings)

    with TestClient(app, follow_redirects=False) as client:
        yield client, engine, avatar.id
    engine.dispose()


def _login(client):
    response = client.post(
        "/admin/login", data={"username": "admin", "password": "example-test-password"}
    )
    assert response.status_code == 302


def test_admin_requires_login_and_preserves_catalog_browsing(admin_catalog):
    client, _, avatar_id = admin_catalog
    avatars = "/admin/avatar/list"
    assert client.get(avatars).headers["location"].endswith("/admin/login")
    assert client.post("/admin/avatar/create").headers["location"].endswith("/admin/login")
    assert (
        client.post("/admin/login", data={"username": "admin", "password": "bad"}).status_code
        == 400
    )
    _login(client)

    assert "Local Avatar" in client.get(avatars, params={"search": "Local Avatar"}).text
    assert "avatar.mp4" in client.get(f"/admin/avatar/details/{avatar_id}").text
    assert "Local Action" in client.get("/admin/frame-sequence/list").text
    voices = client.get("/admin/voice/list", params={"material_type": "emotion"})
    assert "Local Emotion" in voices.text
    assert "Local Timbre" not in voices.text

    unauthorized = client.delete(
        "/admin/avatar/delete",
        params={"pks": str(avatar_id)},
        headers={"Origin": "http://another-origin.test"},
    )
    assert unauthorized.status_code == 403
    assert client.get(f"/admin/avatar/details/{avatar_id}").status_code == 200
    assert client.get("/admin/logout").status_code == 302
    assert client.get(avatars).headers["location"].endswith("/admin/login")


def test_admin_creates_edits_and_deletes_avatars_and_frame_sequences(admin_catalog):
    client, engine, _ = admin_catalog
    _login(client)
    avatar_fields = {"name": "New Avatar", "video_file": "new.mp4", "status": "1"}
    assert client.get("/admin/avatar/create").status_code == 200
    assert client.post("/admin/avatar/create", data=avatar_fields).status_code == 302
    with Session(engine) as session:
        avatar_id = session.scalars(select(Avatar.id).where(Avatar.name == "New Avatar")).one()

    assert (
        client.post(
            f"/admin/avatar/edit/{avatar_id}", data={**avatar_fields, "name": "Renamed Avatar"}
        ).status_code
        == 302
    )
    action_form = client.get("/admin/frame-sequence/create")
    assert action_form.status_code == 200
    assert f"Renamed Avatar ({avatar_id})" in action_form.text
    action_fields = {
        "avatar": str(avatar_id),
        "name": "New Action",
        "video_file": "action.mp4",
        "status": "1",
    }
    assert client.post("/admin/frame-sequence/create", data=action_fields).status_code == 302
    with Session(engine) as session:
        action = session.scalars(
            select(FrameSequence).where(FrameSequence.name == "New Action")
        ).one()
        assert action.avatar_id == avatar_id
        action_id = action.id

    assert (
        client.post(
            f"/admin/frame-sequence/edit/{action_id}", data={**action_fields, "status": "0"}
        ).status_code
        == 302
    )
    with Session(engine) as session:
        assert session.get(FrameSequence, action_id).status == 0

    assert (
        client.delete("/admin/frame-sequence/delete", params={"pks": str(action_id)}).status_code
        == 200
    )
    with Session(engine) as session, session.begin():
        assert session.get(FrameSequence, action_id) is None
        session.add(FrameSequence(avatar_id=avatar_id, name="Linked Action"))

    assert client.delete("/admin/avatar/delete", params={"pks": str(avatar_id)}).status_code == 200
    with Session(engine) as session:
        assert session.get(Avatar, avatar_id) is None
        assert (
            session.scalars(
                select(FrameSequence).where(FrameSequence.avatar_id == avatar_id)
            ).first()
            is None
        )


def test_admin_manages_audio_and_video_records(admin_catalog, tmp_path):
    client, engine, avatar_id = admin_catalog
    audio_path = tmp_path / "audios/mixed.wav"
    video_path = tmp_path / "videos/rendered.mov"
    for path in (audio_path, video_path):
        path.parent.mkdir()
        path.write_bytes(b"existing media")
    with Session(engine) as session, session.begin():
        voice_ids = dict(session.execute(select(Voice.material_type, Voice.id)).all())
        session.add(Audio(message="Other recording"))

    assert client.get("/admin/audio/list").headers["location"].endswith("/admin/login")
    assert client.get("/admin/video/list").headers["location"].endswith("/admin/login")
    _login(client)

    audio_form = client.get("/admin/audio/create")
    assert audio_form.status_code == 200 and "Audio file path" in audio_form.text
    voice_lookup = client.get("/admin/audio/ajax/lookup", params={"name": "voice", "term": "Local"})
    assert voice_lookup.json()["results"] == [{"id": str(voice_ids["timbre"]), "text": "Local Timbre"}]
    emotion_lookup = client.get("/admin/audio/ajax/lookup", params={"name": "emotion", "term": "Local"})
    assert emotion_lookup.json()["results"] == [{"id": str(voice_ids["emotion"]), "text": "Local Emotion"}]
    audio_fields = {
        "message": "Timeline mix", "audio_file": "audios/mixed.wav", "process_status": "success",
        "voice": str(voice_ids["timbre"]), "emotion": str(voice_ids["emotion"]),
    }
    assert client.post("/admin/audio/create", data=audio_fields).status_code == 302
    with Session(engine) as session:
        audio = session.scalars(select(Audio).where(Audio.message == "Timeline mix")).one()
        assert audio.voice_id == voice_ids["timbre"] and audio.emotion_id == voice_ids["emotion"]
        audio_id = audio.id

    audios = client.get("/admin/audio/list", params={"search": "Timeline mix"})
    assert audios.status_code == 200
    assert "Timeline mix" in audios.text and "Other recording" not in audios.text
    assert 'href="http://testserver/admin/video/list"' in audios.text
    audio_details = client.get(f"/admin/audio/details/{audio_id}")
    assert audio_details.status_code == 200 and "audios/mixed.wav" in audio_details.text
    audio_edit = client.get(f"/admin/audio/edit/{audio_id}")
    assert audio_edit.status_code == 200 and "Local Timbre" in audio_edit.text
    assert client.post(
        f"/admin/audio/edit/{audio_id}", data={**audio_fields, "message": "Updated mix", "emotion": "__None"},
    ).status_code == 302

    video_form = client.get("/admin/video/create")
    assert video_form.status_code == 200 and f"Local Avatar ({avatar_id})" in video_form.text
    audio_lookup = client.get("/admin/video/ajax/lookup", params={"name": "audio_file", "term": "Updated mix"})
    assert audio_lookup.json()["results"] == [{"id": str(audio_id), "text": f"audios/mixed.wav ({audio_id})"}]
    video_fields = {
        "avatar": str(avatar_id), "audio_file": str(audio_id), "model_name": "latentsync",
        "video_format": "mov", "video_file": "videos/rendered.mov", "timeline": '{"version": 1}',
        "process_status": "success",
    }
    assert client.post("/admin/video/create", data=video_fields).status_code == 302
    with Session(engine) as session:
        video_id = session.scalars(select(Video.id).where(Video.audio_file_id == audio_id)).one()

    videos = client.get("/admin/video/list", params={"video_format": "mov"})
    assert videos.status_code == 200 and "latentsync" in videos.text
    video_details = client.get(f"/admin/video/details/{video_id}")
    assert video_details.status_code == 200
    assert "videos/rendered.mov" in video_details.text and str(audio_id) in video_details.text
    video_edit = client.get(f"/admin/video/edit/{video_id}")
    assert video_edit.status_code == 200 and "audios/mixed.wav" in video_edit.text
    updated_timeline = '{"version": 1, "duration": 3}'
    assert client.post(
        f"/admin/video/edit/{video_id}", data={**video_fields, "timeline": updated_timeline},
    ).status_code == 302

    denied = client.delete("/admin/audio/delete", params={"pks": str(audio_id)})
    assert "error=" in denied.headers["HX-Redirect"]
    with Session(engine) as session:
        audio = session.get(Audio, audio_id)
        assert audio.message == "Updated mix" and audio.emotion_id is None
        video = session.get(Video, video_id)
        assert video.timeline == updated_timeline and video.audio_file_id == audio_id

    for model, record_id in (("video", video_id), ("audio", audio_id)):
        deleted = client.delete(f"/admin/{model}/delete", params={"pks": str(record_id)})
        assert deleted.status_code == 200 and "error=" not in deleted.headers["HX-Redirect"]
    with Session(engine) as session:
        assert session.get(Audio, audio_id) is None
        assert session.get(Video, video_id) is None
    assert audio_path.is_file() and video_path.is_file()


def test_admin_manages_voices_and_honors_audio_references(admin_catalog):
    client, engine, _ = admin_catalog
    _login(client)
    voice_fields = {
        "name": "New Voice",
        "material_type": "emotion",
        "source_type": "user",
        "wav_file": "voices/new.wav",
        "status": "1",
    }
    voice_form = client.get("/admin/voice/create")
    assert voice_form.status_code == 200
    assert 'value="timbre"' in voice_form.text
    assert client.post("/admin/voice/create", data=voice_fields).status_code == 302
    with Session(engine) as session, session.begin():
        voice = session.scalars(select(Voice).where(Voice.name == "New Voice")).one()
        assert voice.material_type == "emotion"
        assert voice.wav_file == "voices/new.wav"
        voice_id = voice.id
        audio = Audio(emotion_id=voice_id)
        session.add(audio)
        session.flush()
        audio_id = audio.id

    assert (
        client.post(
            f"/admin/voice/edit/{voice_id}",
            data={**voice_fields, "description": "Updated description"},
        ).status_code
        == 302
    )
    denied = client.delete("/admin/voice/delete", params={"pks": str(voice_id)})
    assert "error=" in denied.headers["HX-Redirect"]
    with Session(engine) as session, session.begin():
        assert session.get(Voice, voice_id).description == "Updated description"
        session.delete(session.get(Audio, audio_id))

    assert client.delete("/admin/voice/delete", params={"pks": str(voice_id)}).status_code == 200
    with Session(engine) as session:
        assert session.get(Voice, voice_id) is None
