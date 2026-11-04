import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.api.routes import avatars


def test_action_library_is_scoped_and_serves_only_discovered_media(tmp_path):
    root = tmp_path / "avatars"
    avatar = root / "presenter"
    actions = avatar / "actions"
    actions.mkdir(parents=True)
    (avatar / "manifest.json").write_text(json.dumps({}))
    (avatar / "idle.mp4").write_bytes(b"idle")
    (actions / "wave.mp4").write_bytes(b"wave")
    (actions / "notes.txt").write_text("private")
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"outside")
    (actions / "escape.mp4").symlink_to(outside)
    other = root / "other"
    (other / "actions").mkdir(parents=True)
    (other / "actions" / "other.mp4").write_bytes(b"other")
    app = FastAPI()
    app.state.settings = SimpleNamespace(avatars_dir=str(root))
    app.include_router(avatars.router)
    client = TestClient(app)

    response = client.get("/avatars/presenter/actions")
    assert response.status_code == 200
    items = response.json()["items"]
    assert {item["id"] for item in items} == {"idle.mp4", "actions/wave.mp4"}
    for item in items:
        media = client.get(item["url"])
        assert media.status_code == 200
        assert media.headers["content-type"] == "video/mp4"
    assert client.get("/avatars/presenter/actions/media/actions/escape.mp4").status_code == 404
    assert client.get("/avatars/presenter/actions/media/actions/notes.txt").status_code == 404
    assert client.get("/avatars/presenter/actions/media/%2E%2E/other/actions/other.mp4").status_code == 404
    assert client.get("/avatars/missing/actions").status_code == 404
    assert client.get("/avatars/other/actions").json()["items"][0]["name"] == "other"
