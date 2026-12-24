from __future__ import annotations

from hmac import compare_digest

from fastapi import FastAPI, HTTPException, Request
from sqladmin import Admin, ModelView
from sqladmin.authentication import AuthenticationBackend
from sqladmin.filters import AllUniqueStringValuesFilter, BooleanFilter, OperationColumnFilter
from wtforms import SelectField

from apps.api.core.config import Settings

from .database import create_livetalk_engine
from .models import Audio, Avatar, FrameSequence, Video, Voice


def _check_admin_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    expected = f"{request.url.scheme}://{request.url.netloc}"
    if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"} or (
        origin is not None and origin != expected
    ):
        raise HTTPException(status_code=403, detail="Cross-origin admin request")


class _AdminAuthentication(AuthenticationBackend):
    def __init__(self, password: str, secret_key: str, *, secure_cookie: bool) -> None:
        super().__init__(
            secret_key,
            session_cookie="opentalking_livetalk_admin",
            max_age=8 * 60 * 60,
            https_only=secure_cookie,
        )
        self._password = password.encode()

    async def login(self, request: Request) -> bool:
        _check_admin_origin(request)
        async with request.form() as form:
            password = form.get("password")
            if (
                form.get("username") != "admin"
                or not isinstance(password, str)
                or not compare_digest(password.encode(), self._password)
            ):
                return False
        request.session.clear()
        request.session["user_id"] = "admin"
        return True

    async def authenticate(self, request: Request) -> bool:
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            _check_admin_origin(request)
        return request.session.get("user_id") == "admin"

    async def logout(self, request: Request) -> bool:
        request.session.clear()
        return True


class _AssetView(ModelView):
    can_export = False


def _register_views(admin: Admin) -> None:
    # SQLAdmin binds the session factory to each class at registration.
    class AvatarView(_AssetView, model=Avatar):
        name = "Avatar"
        name_plural = "Avatars"
        column_list = [Avatar.name, Avatar.model_name, Avatar.status, Avatar.process_status]
        column_searchable_list = [Avatar.name, Avatar.model_name]
        column_filters = [
            OperationColumnFilter(Avatar.status),
            AllUniqueStringValuesFilter(Avatar.process_status),
        ]
        column_details_list = [
            Avatar.id,
            *column_list,
            Avatar.gender,
            Avatar.width,
            Avatar.height,
            Avatar.video_file,
            Avatar.storage,
            Avatar.created_time,
            Avatar.update_time,
        ]
        column_default_sort = [(Avatar.created_time, True), (Avatar.id, False)]
        form_columns = [
            Avatar.name,
            Avatar.model_name,
            Avatar.gender,
            Avatar.width,
            Avatar.height,
            Avatar.video_file,
            Avatar.status,
            Avatar.process_status,
        ]

    class FrameSequenceView(_AssetView, model=FrameSequence):
        name = "Frame sequence"
        name_plural = "Frame sequences"
        column_list = [
            FrameSequence.name,
            FrameSequence.avatar_id,
            FrameSequence.model_name,
            FrameSequence.isstatic,
            FrameSequence.status,
            FrameSequence.process_status,
        ]
        column_searchable_list = [FrameSequence.name, FrameSequence.model_name]
        column_filters = [
            BooleanFilter(FrameSequence.isstatic),
            AllUniqueStringValuesFilter(FrameSequence.process_status),
        ]
        column_details_list = [
            FrameSequence.id,
            *column_list,
            FrameSequence.width,
            FrameSequence.height,
            FrameSequence.video_file,
            FrameSequence.video_gif,
            FrameSequence.video_mp4,
            FrameSequence.storage,
            FrameSequence.created_time,
            FrameSequence.update_time,
        ]
        column_default_sort = [(FrameSequence.created_time, True), (FrameSequence.id, False)]
        form_columns = [
            FrameSequence.avatar,
            FrameSequence.name,
            FrameSequence.model_name,
            FrameSequence.width,
            FrameSequence.height,
            FrameSequence.isstatic,
            FrameSequence.video_file,
            FrameSequence.video_gif,
            FrameSequence.video_mp4,
            FrameSequence.status,
            FrameSequence.process_status,
        ]

    class VoiceView(_AssetView, model=Voice):
        name = "Voice"
        name_plural = "Voices"
        column_list = [Voice.name, Voice.material_type, Voice.source_type, Voice.status]
        column_searchable_list = [Voice.name, Voice.description]
        column_filters = [
            AllUniqueStringValuesFilter(Voice.material_type),
            AllUniqueStringValuesFilter(Voice.source_type),
        ]
        column_details_list = [
            Voice.id,
            *column_list,
            Voice.description,
            Voice.text,
            Voice.wav_file,
            Voice.storage,
            Voice.created_time,
            Voice.update_time,
        ]
        column_default_sort = [(Voice.created_time, True), (Voice.id, False)]
        form_columns = [
            Voice.name,
            Voice.material_type,
            Voice.source_type,
            Voice.description,
            Voice.text,
            Voice.wav_file,
            Voice.status,
        ]
        form_overrides = {"material_type": SelectField, "source_type": SelectField}
        form_args = {
            "material_type": {"choices": [("timbre", "Timbre"), ("emotion", "Emotion")]},
            "source_type": {"choices": [("system", "System"), ("user", "User")]},
        }

    class AudioView(_AssetView, model=Audio):
        name = "Audio"
        name_plural = "Audio records"
        column_labels = {Audio.audio_file: "Audio file path", Audio.srts_file: "Subtitle file path"}
        column_list = [Audio.id, Audio.model_name, Audio.message, Audio.process_status, Audio.created_time]
        column_searchable_list = [Audio.model_name, Audio.message]
        column_filters = [
            OperationColumnFilter(Audio.status),
            AllUniqueStringValuesFilter(Audio.process_status),
        ]
        column_details_list = [
            *column_list,
            Audio.voice_id,
            Audio.emotion_id,
            Audio.emo_alpha,
            Audio.duration_factor,
            Audio.audio_file,
            Audio.srts_file,
            Audio.status,
            Audio.storage,
            Audio.update_time,
        ]
        column_default_sort = [(Audio.created_time, True), (Audio.id, False)]
        form_columns = [
            Audio.model_name,
            Audio.message,
            Audio.voice,
            Audio.emotion,
            Audio.emo_alpha,
            Audio.duration_factor,
            Audio.audio_file,
            Audio.srts_file,
            Audio.storage,
            Audio.status,
            Audio.process_status,
        ]
        form_ajax_refs = {
            "voice": {"fields": ["name"], "where": (Voice.material_type == "timbre", Voice.status == 1)},
            "emotion": {"fields": ["name"], "where": (Voice.material_type == "emotion", Voice.status == 1)},
        }

    class VideoView(_AssetView, model=Video):
        name = "Video"
        name_plural = "Videos"
        column_labels = {
            Video.audio_file: "Audio record",
            Video.video_file: "Video file path",
            Video.image_seq: "Image sequence path",
        }
        column_list = [
            Video.id, Video.avatar_id, Video.model_name, Video.video_format,
            Video.process_status, Video.created_time,
        ]
        column_searchable_list = [Video.model_name]
        column_filters = [
            OperationColumnFilter(Video.status),
            AllUniqueStringValuesFilter(Video.process_status),
            AllUniqueStringValuesFilter(Video.video_format),
        ]
        column_details_list = [
            *column_list,
            Video.audio_file_id,
            Video.video_file,
            Video.video_script,
            Video.timeline,
            Video.status,
            Video.storage,
            Video.update_time,
        ]
        column_default_sort = [(Video.created_time, True), (Video.id, False)]
        form_columns = [
            Video.avatar,
            Video.audio_file,
            Video.model_name,
            Video.video_format,
            Video.video_file,
            Video.video_script,
            Video.timeline,
            Video.disable_mouse,
            Video.background,
            Video.seq_format,
            Video.image_seq,
            Video.storage,
            Video.status,
            Video.process_status,
        ]
        form_ajax_refs = {"audio_file": {"fields": ["audio_file", "message", "model_name"]}}

    admin.add_view(AvatarView)
    admin.add_view(FrameSequenceView)
    admin.add_view(VoiceView)
    admin.add_view(AudioView)
    admin.add_view(VideoView)


def mount_livetalk_admin(app: FastAPI, settings: Settings) -> None:
    password = settings.livetalk_admin_password.get_secret_value()
    secret_key = settings.livetalk_admin_secret_key.get_secret_value()
    if not password and not secret_key:
        return
    if not password.strip() or not secret_key.strip():
        raise ValueError(
            "Set both OPENTALKING_LIVETALK_ADMIN_PASSWORD and "
            "OPENTALKING_LIVETALK_ADMIN_SECRET_KEY to enable /admin."
        )

    try:
        engine = create_livetalk_engine(settings.livetalk_sqlite_path)
    except OSError as exc:
        raise RuntimeError(
            "Cannot open the local admin database. Check OPENTALKING_LIVETALK_SQLITE_PATH."
        ) from exc
    admin = Admin(
        app,
        engine,
        title="OpenTalking Asset Catalog",
        authentication_backend=_AdminAuthentication(
            password, secret_key, secure_cookie=settings.livetalk_admin_secure_cookie
        ),
    )
    _register_views(admin)
