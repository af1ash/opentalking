from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session

from apps.api.core.config import Settings
from apps.api.database.livetalk.admin import mount_livetalk_admin
from apps.api.database.livetalk.models import Avatar, Base, FrameSequence, Voice


def test_admin_requires_login_and_only_allows_reading_the_local_catalog(tmp_path):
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
    engine.dispose()

    settings = Settings(
        _env_file=None,
        livetalk_sqlite_path=str(database_path),
        livetalk_admin_password="example-test-password",
        livetalk_admin_secret_key="example-test-session-key",
    )
    app = FastAPI()
    mount_livetalk_admin(app, settings)

    with TestClient(app, follow_redirects=False) as client:
        avatars = "/admin/avatar/list"
        assert client.get(avatars).headers["location"].endswith("/admin/login")
        assert (
            client.post("/admin/login", data={"username": "admin", "password": "bad"}).status_code
            == 400
        )
        assert (
            client.post(
                "/admin/login", data={"username": "admin", "password": "example-test-password"}
            ).status_code
            == 302
        )

        assert "Local Avatar" in client.get(avatars, params={"search": "Local Avatar"}).text
        assert "avatar.mp4" in client.get(f"/admin/avatar/details/{avatar.id}").text
        assert "Local Action" in client.get("/admin/frame-sequence/list").text
        voices = client.get("/admin/voice/list", params={"material_type": "emotion"})
        assert "Local Emotion" in voices.text
        assert "Local Timbre" not in voices.text

        assert client.post("/admin/avatar/create").status_code == 403
        assert client.post(f"/admin/avatar/edit/{avatar.id}").status_code == 403
        assert (
            client.delete("/admin/avatar/delete", params={"pks": str(avatar.id)}).status_code == 403
        )

        assert client.get("/admin/logout").status_code == 302
        assert client.get(avatars).headers["location"].endswith("/admin/login")
