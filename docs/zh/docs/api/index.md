# API 接口

OpenTalking 暴露由 `apps/api/routes/` 定义的 REST、Server-Sent Events 与 WebSocket
接口，分组如下：

| 分组 | 用途 | 文档 |
|------|------|------|
| 健康检查与模型 | 存活探针、队列检视、能力发现。 | [健康检查与模型](health.md) |
| 数字人形象 | Avatar bundle 目录与自定义形象上传。 | [数字人形象](avatars.md) |
| 会话 | 会话生命周期、对话交互、WebRTC 信令。 | [会话](sessions.md) |
| 流媒体输出 | RTMPS/WHIP 推送、WHEP 接收与本地测试 harness。 | [流媒体输出](streaming.md) |
| 视频创作分片 RTMPS | 视频生成过程中分片发布 RTMPS 的架构、实施步骤与验收。 | [视频创作分片 RTMPS](video-creation-rtmps-execution.md) |
| TTS 与音色 | 一次性 TTS 预览与复刻音色管理。 | [TTS 与音色](tts-and-voices.md) |
| 事件与流式接口 | Server-Sent Events 流与音频 WebSocket 协议。 | [事件与流式接口](events.md) |

## Base URL 与鉴权

默认 Base URL 为 `http://localhost:8000`。生产部署通常在上游反向代理终结 TLS 与
鉴权。OpenTalking 自身不对路由强制鉴权；将 API 公开暴露的部署应在网关层实现鉴权。

`OPENTALKING_CORS_ORIGINS` 环境变量控制允许的跨域 origin，详见
[配置 §3](../../tutorials/configuration.md#3)。

## 请求与响应约定

除特别说明外，请求与响应体格式为 `application/json`。Avatar 与音色复刻端点使用
multipart 上传（`multipart/form-data`）。

- 成功响应返回 HTTP `200` 与 JSON 体。
- 校验失败返回 HTTP `400`，payload 为 `{"detail": "..."}`。
- 资源缺失返回 HTTP `404`。
- 上游服务（DashScope、OmniRT）的鉴权与授权错误转换为 HTTP `502`，原始错误文本置于 `detail` 字段。
- 服务端错误返回 HTTP `500`，message 为通用提示；具体异常已记录到日志。

标识符格式：

- `session_id` —— 会话创建时分配的 UUID4 字符串。
- `avatar_id` —— slug 格式字符串（字母、数字、连字符、下划线、中文字符），由 avatar 的 `manifest.json` 定义。
- 音色 `entry_id` —— SQLite 音色目录中的整型主键。
- `job_id` —— FlashTalk 离线 bundle 任务分配的 UUID4 字符串。

## 离线视频时间线

`GET /offline-video/livetalk/avatars` 默认从本地 SQLite 读取启用的形象，按创建时间倒序返回。`items` 中每项包含 `id`、`name`、`width`、`height`、`preview_url` 和 `poster_url`。形象没有素材路径时，两个 URL 均为 `null`。SQLite 默认位于 `./data/db.sqlite3`，可通过 `OPENTALKING_LIVETALK_SQLITE_PATH` 指定。数据库不可读时返回 HTTP 503。

本地模式下，动作和音色列表也读取 SQLite。形象预览、动作视频、封面和音色试听使用数据库记录引用的本地文件。媒体路径默认相对于数据库目录，也可通过 `OPENTALKING_LIVETALK_MEDIA_ROOT` 配置。媒体文件不可用时返回 HTTP 404，预览、动作视频和音色试听支持 HTTP Range。

形象、动作、音色和情绪参考列表及其媒体端点都接受 `source=local` 或 `source=livetalk`。省略时使用 `OPENTALKING_OFFLINE_VIDEO_CATALOG_SOURCE`，默认为 `local`。LiveTalk 模式下，OpenTalking 分别转发 `avatar/retrieve`、`framesequence/retrieve` 和 `voice/retrieve`，媒体链接也指向对应来源。

形象封面有透明通道时返回 PNG。动作列表提供 `poster_url` 和以秒为单位的 `duration`。`packed_alpha` 为 `true` 时，预览视频左半是 RGB，右半是灰度 alpha，动作封面返回合成后的透明 PNG。普通动作视频的封面为 JPEG。

透明动作封面的 `X-Preview-Alpha-Mode` 响应头为 `straight`。封面和浏览器播放预览均直接使用左侧 RGB 和右侧灰度 alpha。

`POST /offline-video/livetalk/video` 接收 multipart 表单中的 WAV 文件 `audio_file`、时间线 JSON 字符串 `timeline` 和可选的动作脚本数组字符串 `vscript`。OpenTalking 将两个文本字段独立转发给配置的渲染后端。默认调用 LiveTalk 的 `POST /digital-human/api/video/create`。设置 `OPENTALKING_OFFLINE_VIDEO_BACKEND=omnirt` 后，调用 OmniRT 的 `POST /v1/audio2video/latentsync`，有时间线时以 `timeline` 为准。

成片请求也接受 `?source=local` 或 `?source=livetalk`，省略时沿用素材来源配置。`local` 将 WAV 存到媒体目录，并直接写入 `digital_human_audio` 后把 `audio_id` 发给渲染后端。使用 OmniRT 渲染时，OpenTalking 将成片也写入 `digital_human_video` 并关联混音。使用 LiveTalk 渲染时，视频记录由 LiveTalk 写入。两种情况下，渲染后端都需使用和 OpenTalking 相同的 SQLite 与媒体目录。`livetalk` 通过 LiveTalk 的 `POST /digital-human/api/audio/upload` 注册混音。

`GET /offline-video/livetalk/audios` 和 `GET /offline-video/livetalk/videos` 从配置的 SQLite 列出状态正常的记录，按创建时间倒序，支持 `limit` 和 `offset`。返回的 `media_url` 指向本地媒体接口，可用于播放和范围读取。用 `source=local` 生成的成片会在响应中提供 `audio_id` 和 `video_id`，可通过这两个 UUID 访问 `/audios/{audio_id}/media` 和 `/videos/{video_id}/media`。

表单字段 `vformat` 接受 `mov`、`mkv` 或 `mp4`，默认 `mp4`。OpenTalking 将它作为 `vformat` 转发给渲染服务，并按所选格式保存和下载成片。

时间线对象包含 `version: 1`、`time_unit: "seconds"`、帧率 `fps`、总时长 `duration` 和有序片段数组 `clips`。`fps` 支持 24、30 和 50，默认 24，并用作导出帧率。
顶层的 `resolution` 记录所选输出的像素宽高 `width` 和 `height`，`aspect_ratio` 记录所选画幅比例，例如 `"9:16"`。

- 片段的 `id` 标识单次使用，`kind` 区分 `video` 和 `audio`。轨道 `track` 从 0 开始，两条视频轨分别为 0 和 1，音频轨为 2。重叠时使用轨道号较高的视频，同轨取数组中靠后的片段。
- `start` 和 `duration` 描述片段在时间线上的位置和长度。`source_start` 与 `source_end` 是裁剪后的源区间，`playback_rate` 是相对源素材的播放倍速。源出点等于源入点加上时间线时长乘以倍速。
- `source` 提供源素材的 `id`、`origin`、`name` 和原始 `duration`。动作使用 LiveTalk UUID，生成配音使用所选后端模式返回的素材 UUID，已生成的视频使用 OpenTalking 导出 ID，本地素材使用时间线内的引用。生成配音的 `source` 还包含 `audio_id`、`voice_id`、`model_name` 和 `mime_type`，`narration_id` 将片段关联到文本卡片。

`POST /offline-video/livetalk/audio` 返回 WAV，响应头 `X-LiveTalk-Audio-Id` 和 `X-LiveTalk-TTS-Model` 提供 LiveTalk 生成的音频 UUID 和合成模型。OmniRT 模式调用 `POST /v1/text2audio/indextts`，使用 `X-Offline-Audio-Id`（OpenTalking 生成的时间线素材 UUID）和 `X-Offline-TTS-Model`。

音频请求接受 `duration_factor`（0.5–2.0，默认 1.0）、`emo_alpha`（0–1.0，默认 1.0）和可选的 `emo_prompt_id`（默认空）。`GET /offline-video/livetalk/voices?material_type=emotion` 从所选素材来源返回情绪参考，其 ID 用于 `emo_prompt_id`。生成配音的时间线 `source` 会记录此次合成的参数。

当前视频合成使用已混合的 WAV。时间线 JSON 随任务保存，源媒体文件独立于 JSON。
上传混合音频时，`message` 传入按片段起始时间排列、用换行拼接的配音原文，`voice` 传入生成时选中的 LiveTalk 音色 UUID。本地导入的音频没有配音文案时只参与混音。

## 端点汇总

| 方法 | 路径 | 分组 |
|------|------|------|
| `GET` | `/health` | 健康检查与模型 |
| `GET` | `/healthz` | 健康检查与模型 |
| `GET` | `/queue/status` | 健康检查与模型 |
| `GET` | `/models` | 健康检查与模型 |
| `GET` | `/avatars` | 数字人形象 |
| `GET` | `/avatars/{avatar_id}` | 数字人形象 |
| `GET` | `/avatars/{avatar_id}/preview` | 数字人形象 |
| `POST` | `/avatars/custom` | 数字人形象 |
| `DELETE` | `/avatars/{avatar_id}` | 数字人形象 |
| `POST` | `/sessions` | 会话 |
| `POST` | `/sessions/customize` | 会话 |
| `POST` | `/sessions/customize/prompt` | 会话 |
| `POST` | `/sessions/customize/reference` | 会话 |
| `GET` | `/sessions/{session_id}` | 会话 |
| `POST` | `/sessions/{session_id}/start` | 会话 |
| `POST` | `/sessions/{session_id}/speak` | 会话 |
| `POST` | `/sessions/{session_id}/transcribe` | 会话 |
| `POST` | `/sessions/{session_id}/speak_audio` | 会话 |
| `POST` | `/sessions/{session_id}/speak_flashtalk_audio` | 会话 |
| `POST` | `/sessions/{session_id}/interrupt` | 会话 |
| `POST` | `/sessions/{session_id}/webrtc/offer` | 会话 |
| `POST` | `/sessions/{session_id}/flashtalk-recording/start` | 会话 |
| `POST` | `/sessions/{session_id}/flashtalk-recording/stop` | 会话 |
| `GET` | `/sessions/{session_id}/flashtalk-recording` | 会话 |
| `POST` | `/sessions/{session_id}/flashtalk-offline-bundle` | 会话 |
| `GET` | `/sessions/{session_id}/flashtalk-offline-bundle/{job_id}` | 会话 |
| `GET` | `/sessions/{session_id}/flashtalk-offline-bundle/{job_id}/download` | 会话 |
| `DELETE` | `/sessions/{session_id}` | 会话 |
| `WS` | `/sessions/{session_id}/speak_audio_stream` | 事件与流式接口 |
| `GET` | `/sessions/{session_id}/events` | 事件与流式接口 |
| `POST` | `/tts/preview` | TTS 与音色 |
| `GET` | `/voices` | TTS 与音色 |
| `POST` | `/voices/clone` | TTS 与音色 |
| `DELETE` | `/voices/{entry_id}` | TTS 与音色 |
| `GET` | `/voice-uploads/{token}` | TTS 与音色 |
| `POST` | `/offline-video/livetalk/video` | 离线视频时间线 |
| `GET` | `/offline-video/livetalk/avatars` | 离线视频时间线 |
| `GET` | `/offline-video/livetalk/avatars/{avatar_id}/preview` | 离线视频时间线 |
| `GET` | `/offline-video/livetalk/avatars/{avatar_id}/poster` | 离线视频时间线 |
| `GET` | `/offline-video/livetalk/avatars/{avatar_id}/actions` | 离线视频时间线 |
| `GET` | `/offline-video/livetalk/actions/{action_id}/media` | 离线视频时间线 |
| `GET` | `/offline-video/livetalk/actions/{action_id}/poster` | 离线视频时间线 |
| `GET` | `/offline-video/livetalk/voices` | 离线视频时间线 |
| `GET` | `/offline-video/livetalk/voices/{voice_id}/sample` | 离线视频时间线 |

## 典型请求顺序

完整的客户端交互通常遵循下述序列。

```mermaid
sequenceDiagram
    participant C as 客户端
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
    note over C,API: 流持续保持

    C->>API: POST /sessions/{id}/speak
    API-->>C: 200（播报事件经 SSE 推送）

    C->>API: DELETE /sessions/{id}
    API-->>C: 200
```

## OpenAPI 规范

FastAPI 自动生成完整的 OpenAPI 3.x 规范，可通过以下端点访问：

- 交互式文档（Swagger UI）：`<base>/docs`
- 替代交互式文档（ReDoc）：`<base>/redoc`
- 原始规范（JSON）：`<base>/openapi.json`

字段级精确类型与校验规则以 OpenAPI 规范为准。生成客户端 SDK 与编写集成测试时应以
规范为权威来源，本文档仅作为参考说明。

## 源文件

| 文件 | 路由 |
|------|------|
| `apps/api/routes/health.py` | `/health`、`/healthz`、`/queue/status` |
| `apps/api/routes/models.py` | `/models` |
| `apps/api/routes/avatars.py` | `/avatars/*` |
| `apps/api/routes/sessions.py` | `/sessions/*` |
| `apps/api/routes/tts_preview.py` | `/tts/preview` |
| `apps/api/routes/voices.py` | `/voices/*`、`/voice-uploads/{token}` |
| `apps/api/routes/events.py` | `/sessions/{id}/events`（SSE） |
| `apps/api/schemas/session.py` | 会话的请求与响应模型。 |
| `apps/api/schemas/avatar.py` | `AvatarSummary` 响应模型。 |

## 形象动作视频

- `GET /avatars/{avatar_id}/actions`：返回 `{ "items": [{ "id": "actions/wave.mp4", "name": "wave", "kind": "video", "url": "/avatars/presenter/actions/media/actions/wave.mp4" }] }`。从当前形象的 `actions`、`motions`、`videos`、`source` 子目录和已有预览视频发现素材。
- `GET /avatars/{avatar_id}/actions/media/{asset_path}`：按媒体类型返回已发现的动作视频。形象不存在或路径不属于该形象动作库时返回 HTTP 404。
