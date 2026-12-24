# API Interfaces

OpenTalking exposes a REST, Server-Sent Events, and WebSocket interface defined in
`apps/api/routes/`. The interface is organized into the following groups:

| Group | Purpose | Documentation |
|-------|---------|--------------|
| Health and Models | Liveness probes, queue introspection, and capability discovery. | [Health and Models](health.md) |
| Avatars | Avatar bundle catalog and custom avatar upload. | [Avatars](avatars.md) |
| Sessions | Session lifecycle, conversational interaction, WebRTC signaling. | [Sessions](sessions.md) |
| Streaming outputs | RTMPS/WHIP publishing, WHEP playback, and the local test harness. | [Streaming outputs](streaming.md) |
| TTS and Voices | One-off TTS preview and cloned voice management. | [TTS and Voices](tts-and-voices.md) |
| Events and Streaming | Server-Sent Events stream and audio WebSocket protocol. | [Events and Streaming](events.md) |

## Base URL and authentication

The default base URL is `http://localhost:8000`. Production deployments terminate TLS
and authentication at an upstream reverse proxy. OpenTalking itself does not require
authentication for its routes; deployments that expose the API publicly should
implement authentication at the gateway layer.

The `OPENTALKING_CORS_ORIGINS` environment variable controls which origins may issue
cross-origin requests; see [Configuration §3](../../tutorials/configuration.md#3-production-deployment).

## Request and response conventions

Unless otherwise noted, request and response bodies use `application/json`. Multipart
uploads (`multipart/form-data`) are used by avatar and voice-cloning endpoints.

- Successful responses return HTTP `200` with a JSON body.
- Validation errors return HTTP `400` with a `{"detail": "..."}` payload.
- Missing resources return HTTP `404`.
- Authentication and authorization errors raised by upstream services (DashScope, OmniRT) are translated to HTTP `502` with the upstream error text in `detail`.
- Server-side errors return HTTP `500` with a generic message; the actual exception is logged.

Identifier formats:

- `session_id` — UUID4 string assigned at session creation.
- `avatar_id` — slug-format string (alphanumeric, hyphen, underscore, CJK characters), as defined by the avatar's `manifest.json`.
- `voice entry_id` — integer primary key from the SQLite voice catalog.
- `job_id` — UUID4 string assigned to a FlashTalk offline bundle job.

## Offline video timeline

`GET /offline-video/livetalk/avatars` reads active avatars from local SQLite by default and returns the newest first. Each entry in `items` includes `id`, `name`, `width`, `height`, `preview_url`, and `poster_url`. Both URLs are `null` for an avatar without a media path. The database defaults to `./data/db.sqlite3` and can be set with `OPENTALKING_LIVETALK_SQLITE_PATH`. The endpoint returns HTTP 503 if it cannot read the database.

In local mode, the action and voice catalogs also read SQLite. Avatar previews, action videos, posters, and voice samples use the local files referenced by those records. Paths are relative to the database directory by default. Set `OPENTALKING_LIVETALK_MEDIA_ROOT` to choose a different media root. Unavailable files return HTTP 404. Previews, action videos, and voice samples support HTTP Range requests.

The avatar, action, timbre and emotion catalog and media endpoints accept `source=local` or `source=livetalk`. With no query parameter, they use `OPENTALKING_OFFLINE_VIDEO_CATALOG_SOURCE`, which defaults to `local`. In LiveTalk mode, OpenTalking proxies `avatar/retrieve`, `framesequence/retrieve` and `voice/retrieve`, and returned media links keep the selected source.

Avatar posters are PNG when an image has transparency. The action catalog provides `poster_url` and `duration` in seconds. When `packed_alpha` is `true`, the preview video stores RGB in the left half and the grayscale alpha mask in the right half. Action posters are transparent PNG for packed-alpha previews and JPEG for ordinary action videos.

Transparent action posters send `X-Preview-Alpha-Mode: straight`. Both the poster and video preview use the left-hand RGB and right-hand grayscale alpha directly.

`POST /offline-video/livetalk/video` accepts a multipart form with the WAV file as `audio_file`, the timeline JSON string as `timeline`, and an optional motion-script array string as `vscript`. OpenTalking forwards the two text fields separately to the configured renderer. It uses LiveTalk's `POST /digital-human/api/video/create` by default. With `OPENTALKING_OFFLINE_VIDEO_BACKEND=omnirt`, it calls OmniRT's `POST /v1/audio2video/latentsync`, where `timeline` takes precedence.

Video creation also accepts `?source=local` or `?source=livetalk` and defaults to the configured catalog source. With `local`, OpenTalking saves the WAV under the media root, inserts it into `digital_human_audio`, and sends its `audio_id` to the renderer. OpenTalking stores a completed OmniRT render in `digital_human_video` and links it to the mix. LiveTalk records its own renders. In both cases the renderer needs access to the same SQLite database and media root as OpenTalking. The `livetalk` source registers the mix through LiveTalk's `POST /digital-human/api/audio/upload`.

`GET /offline-video/livetalk/audios` and `GET /offline-video/livetalk/videos` list active records from SQLite, newest first, with `limit` and `offset` pagination. The returned `media_url` points to the local file and supports HTTP Range requests. Exports created with `source=local` return the `audio_id` and `video_id` for `/audios/{audio_id}/media` and `/videos/{video_id}/media`.

The `vformat` form field accepts `mov`, `mkv`, or `mp4`, with `mp4` as the default. OpenTalking forwards `vformat` to the renderer and uses the selected format for saved exports and downloads.

The timeline object contains `version: 1`, `time_unit: "seconds"`, the frame rate `fps`, the total `duration`, and the ordered `clips` array. The supported rates are 24, 30, and 50 fps, with 24 fps as the default. LiveTalk uses this value when exporting the video.
The top-level `resolution` stores the selected output's pixel `width` and `height`, and `aspect_ratio` stores the selected aspect ratio, such as `"9:16"`.

- Each clip has its own `id` and a `kind` of `video` or `audio`. Video tracks are 0 and 1, and the audio track is 2. Overlapping video clips favor the higher track and then the later array entry.
- The `start` and `duration` fields describe the clip's position and length on the timeline. The trimmed source range is `source_start` to `source_end`, and `playback_rate` is the multiplier relative to the source. The source out point equals the source in point plus timeline duration multiplied by playback rate.
- The `source` object includes the asset's `id`, `origin`, `name`, and original `duration`. Actions use LiveTalk UUIDs, generated narration uses the UUID returned by the selected backend mode, generated videos use OpenTalking export IDs, and local imports use timeline-scoped references. Generated narration also records `audio_id`, `voice_id`, `model_name`, and `mime_type` in `source`. The `narration_id` field links it to its text card.

`POST /offline-video/livetalk/audio` returns WAV. LiveTalk mode uses the `X-LiveTalk-Audio-Id` and `X-LiveTalk-TTS-Model` headers. OmniRT mode calls `POST /v1/text2audio/indextts` and uses `X-Offline-Audio-Id` for the timeline asset UUID generated by OpenTalking and `X-Offline-TTS-Model` for the model name.

The audio request accepts `duration_factor` (0.5–2.0, default 1.0), `emo_alpha` (0–1.0, default 1.0), and an optional `emo_prompt_id`. `GET /offline-video/livetalk/voices?material_type=emotion` uses the selected catalog source and supplies reference IDs for `emo_prompt_id`. Generated narration records the synthesis settings in its timeline `source`.

Video generation currently uses the mixed WAV. The timeline JSON is stored with the job, and source media files are separate from the JSON.
When uploading the mix, `message` contains the original narration text joined with newlines in clip start order. The `voice` field carries the LiveTalk voice UUID selected at generation time. Local audio without narration text contributes only to the mix.

## Endpoint summary

| Method | Path | Group |
|--------|------|-------|
| `GET` | `/health` | Health and Models |
| `GET` | `/healthz` | Health and Models |
| `GET` | `/queue/status` | Health and Models |
| `GET` | `/models` | Health and Models |
| `GET` | `/avatars` | Avatars |
| `GET` | `/avatars/{avatar_id}` | Avatars |
| `GET` | `/avatars/{avatar_id}/preview` | Avatars |
| `POST` | `/avatars/custom` | Avatars |
| `DELETE` | `/avatars/{avatar_id}` | Avatars |
| `POST` | `/sessions` | Sessions |
| `POST` | `/sessions/customize` | Sessions |
| `POST` | `/sessions/customize/prompt` | Sessions |
| `POST` | `/sessions/customize/reference` | Sessions |
| `GET` | `/sessions/{session_id}` | Sessions |
| `POST` | `/sessions/{session_id}/start` | Sessions |
| `POST` | `/sessions/{session_id}/speak` | Sessions |
| `POST` | `/sessions/{session_id}/transcribe` | Sessions |
| `POST` | `/sessions/{session_id}/speak_audio` | Sessions |
| `POST` | `/sessions/{session_id}/speak_flashtalk_audio` | Sessions |
| `POST` | `/sessions/{session_id}/interrupt` | Sessions |
| `POST` | `/sessions/{session_id}/webrtc/offer` | Sessions |
| `POST` | `/sessions/{session_id}/flashtalk-recording/start` | Sessions |
| `POST` | `/sessions/{session_id}/flashtalk-recording/stop` | Sessions |
| `GET` | `/sessions/{session_id}/flashtalk-recording` | Sessions |
| `POST` | `/sessions/{session_id}/flashtalk-offline-bundle` | Sessions |
| `GET` | `/sessions/{session_id}/flashtalk-offline-bundle/{job_id}` | Sessions |
| `GET` | `/sessions/{session_id}/flashtalk-offline-bundle/{job_id}/download` | Sessions |
| `DELETE` | `/sessions/{session_id}` | Sessions |
| `WS` | `/sessions/{session_id}/speak_audio_stream` | Events and Streaming |
| `GET` | `/sessions/{session_id}/events` | Events and Streaming |
| `POST` | `/tts/preview` | TTS and Voices |
| `GET` | `/voices` | TTS and Voices |
| `POST` | `/voices/clone` | TTS and Voices |
| `DELETE` | `/voices/{entry_id}` | TTS and Voices |
| `GET` | `/voice-uploads/{token}` | TTS and Voices |
| `POST` | `/offline-video/livetalk/video` | Offline video timeline |
| `GET` | `/offline-video/livetalk/avatars` | Offline video timeline |
| `GET` | `/offline-video/livetalk/avatars/{avatar_id}/preview` | Offline video timeline |
| `GET` | `/offline-video/livetalk/avatars/{avatar_id}/poster` | Offline video timeline |
| `GET` | `/offline-video/livetalk/avatars/{avatar_id}/actions` | Offline video timeline |
| `GET` | `/offline-video/livetalk/actions/{action_id}/media` | Offline video timeline |
| `GET` | `/offline-video/livetalk/actions/{action_id}/poster` | Offline video timeline |
| `GET` | `/offline-video/livetalk/voices` | Offline video timeline |
| `GET` | `/offline-video/livetalk/voices/{voice_id}/sample` | Offline video timeline |

## Typical request sequence

A complete client interaction typically follows the sequence below.

```mermaid
sequenceDiagram
    participant C as Client
    participant API as API

    C->>API: GET /models
    API-->>C: { models: [...] }

    C->>API: GET /avatars
    API-->>C: [ AvatarSummary, ... ]

    C->>API: POST /sessions
    API-->>C: { session_id, status: "created" }

    C->>API: POST /sessions/{id}/webrtc/offer
    API-->>C: { sdp: <answer>, type: "answer" }

    C->>API: GET /sessions/{id}/events (SSE)
    note over C,API: stream remains open

    C->>API: POST /sessions/{id}/speak
    API-->>C: 200 (speech events delivered via SSE)

    C->>API: DELETE /sessions/{id}
    API-->>C: 200
```

## OpenAPI specification

A complete OpenAPI 3.x specification is generated by FastAPI and is available at the
following endpoints:

- Interactive documentation (Swagger UI): `<base>/docs`
- Alternative interactive documentation (ReDoc): `<base>/redoc`
- Raw specification (JSON): `<base>/openapi.json`

The OpenAPI specification is authoritative for exact field-level types and validation
rules. Generated client SDKs and integration tests should source their definitions
from the specification rather than this documentation.

## Source files

| File | Routes |
|------|--------|
| `apps/api/routes/health.py` | `/health`, `/healthz`, `/queue/status` |
| `apps/api/routes/models.py` | `/models` |
| `apps/api/routes/avatars.py` | `/avatars/*` |
| `apps/api/routes/sessions.py` | `/sessions/*` |
| `apps/api/routes/tts_preview.py` | `/tts/preview` |
| `apps/api/routes/voices.py` | `/voices/*`, `/voice-uploads/{token}` |
| `apps/api/routes/events.py` | `/sessions/{id}/events` (SSE) |
| `apps/api/schemas/session.py` | Request and response models for sessions. |
| `apps/api/schemas/avatar.py` | `AvatarSummary` response model. |

## Avatar action videos

- `GET /avatars/{avatar_id}/actions`: returns `{ "items": [{ "id": "actions/wave.mp4", "name": "wave", "kind": "video", "url": "/avatars/presenter/actions/media/actions/wave.mp4" }] }`. Videos are discovered inside the selected avatar's `actions`, `motions`, `videos`, and `source` directories, plus its preview video.
- `GET /avatars/{avatar_id}/actions/media/{asset_path}`: serves a discovered action video using its media type. Missing avatars and paths outside the discovered library return HTTP 404.
