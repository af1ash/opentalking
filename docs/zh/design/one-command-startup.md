# OpenTalking 与 OmniRT 一键启动设计

在现有 `opentalking` CLI 下增加 `stack` 子命令。首次准备好虚拟环境、权重和素材后，日常在 OpenTalking 仓库执行 `opentalking stack up`。命令读取一次机器配置，按依赖顺序启动进程，等待就绪后打印 Studio 地址。第一版优先跑通离线视频制作，另外提供 `mock` 配置验证基础启动流程。

## 现有启动链路

- `scripts/quickstart/start_all.sh` 已能启动 `opentalking-unified` 和 Vite WebUI。`--omnirt URL` 只把地址传给 OpenTalking API。QuickTalk、Wav2Lip、FlashTalk、MuseTalk 目前各有启动脚本，管理各自的环境、权重和后台进程。[现有启动入口](../../../scripts/quickstart/start_all.sh)
- 离线配音可在 IndexTTS 2.5 环境中运行 `python -m omnirt serve-text2audio`。离线渲染由 OmniRT 环境的 `python -m omnirt serve --backend cuda` 提供，接到成片请求时再调用独立的 LatentSync Python。OmniRT HTTP 环境需要 `server` 和 `timeline` 扩展，后者提供 PyAV。[离线视频配置](../usage/webui/video-creation.md)
- 素材来源与渲染后端分别配置。本地素材模式下，OpenTalking 直接把混音和 OmniRT 成片写入 SQLite 与媒体目录。LiveTalk 素材模式通过 LiveTalk 注册混音。IndexTTS 读取音色和情绪参考，LatentSync 读取形象、动作和混音。它们须能读取所选素材来源实际使用的数据库和媒体目录，保留素材 UUID。[离线生成路由](../../../apps/api/routes/livetalk.py)

## 用户入口

以下为拟新增命令。未激活 OpenTalking 虚拟环境时，可直接用 `./.venv/bin/opentalking`。

```bash
opentalking stack up                       # 使用机器配置中的默认模式
opentalking stack up --profile mock        # 只启动统一 API 和 WebUI
opentalking stack doctor                   # 检查当前配置所需的依赖
opentalking stack status                   # 查看本次启动的服务状态
opentalking stack logs omnirt-video -f
opentalking stack down                     # 停止本次启动的本地进程
```

| 模式 | 启动内容 | 依赖 |
| --- | --- | --- |
| `offline` | OmniRT LatentSync HTTP、OmniRT IndexTTS HTTP、OpenTalking 统一 API、WebUI | 共享素材库、LatentSync CUDA 环境。使用 LiveTalk 远程素材时需要其 API |
| `mock` | OpenTalking 统一 API、WebUI | 用于验证页面和 API 的启动 |
| `realtime`（后续） | OmniRT 所选实时模型、统一 API、WebUI | 按模型配置 CUDA 或 Ascend、LLM/STT/TTS。远程 OmniRT 作为外部地址接入 |

## 机器配置

提交 `scripts/quickstart/stack.example.toml`。每台机器复制成已被 `*.local` 忽略的 `scripts/quickstart/stack.toml.local`，也可通过 `--config` 指定文件。示例中的绝对路径按机器填写，相对路径按配置文件目录解析。服务凭据沿用 OpenTalking `.env` 或已有环境变量，由需要它们的进程读取。

```toml
profile = "offline"

[ports]
web = 5173
api = 8000
omnirt_video = 9000
omnirt_tts = 9012

[livetalk]
# 仅在使用 LiveTalk HTTP 素材时需要其 API 地址
base_url = "http://127.0.0.1:18000"
sqlite = "/srv/livetalk/data/db.sqlite3"
media_root = "/srv/livetalk/data"

[omnirt]
repo = "/srv/omnirt"
# 默认使用 repo 下的 .venv/bin/python，可在机器配置中覆盖

[latentsync]
repo = "/srv/LatentSync"
python = "/srv/LatentSync/.venv/bin/python"
unet_config = "/srv/LatentSync/configs/unet/stage2_512.yaml"
checkpoint = "/srv/LatentSync/checkpoints/LatentSync-1.6/latentsync_unet.pt"
model_dir = "/srv/LatentSync/checkpoints"

[indextts]
python = "/srv/index-tts/.venv/bin/python"
model_dir = "/srv/models/IndexTTS-2.5"
prompt_audio = "/srv/models/IndexTTS-2.5/prompt.wav"
device = "cuda:0"
```

启动器把端口和路径转换为各进程已支持的命令参数与环境变量，避免在多个文件重复填地址。

| 进程 | 注入配置 |
| --- | --- |
| OpenTalking API | `OPENTALKING_OFFLINE_VIDEO_BACKEND=omnirt`、`OPENTALKING_OFFLINE_VIDEO_OMNIRT_ENDPOINT=http://127.0.0.1:9000`、`OPENTALKING_OFFLINE_VIDEO_OMNIRT_TTS_URL=http://127.0.0.1:9012/v1/text2audio/indextts`。本地素材模式使用 `OPENTALKING_LIVETALK_SQLITE_PATH` 和 `OPENTALKING_LIVETALK_MEDIA_ROOT`。远程素材模式使用 `OPENTALKING_LIVETALK_BASE_URL` |
| OmniRT 视频 | `OMNIRT_LIVETALK_SQLITE_PATH`、`OMNIRT_LIVETALK_MEDIA_ROOT`、`OMNIRT_LATENTSYNC_REPO_PATH`、`OMNIRT_LATENTSYNC_PYTHON_EXECUTABLE`、`OMNIRT_LATENTSYNC_UNET_CONFIG`、`OMNIRT_LATENTSYNC_CHECKPOINT`、`OMNIRT_LATENTSYNC_MODEL_DIR` |
| OmniRT 配音 | 同一套 `OMNIRT_LIVETALK_*` 路径，另设 `OMNIRT_INDEXTTS_RUNTIME=1`、`OMNIRT_INDEXTTS_MODEL=IndexTeam/IndexTTS-2.5` 以及模型目录、`config.yaml`、参考音频和设备 |
| WebUI | `VITE_BACKEND_PORT` 跟随 API 端口。调用现有 Vite 入口并传入 `--strictPort`，默认使用已构建的前端 |

离线配置使用专用 OmniRT 地址。实时模式使用 `OMNIRT_ENDPOINT`，可以指向另一台机器。每个服务使用自己的 Python 可执行文件和工作目录，日常启动无需手工 `source` 多套环境。本地 API 和推理服务默认绑定 `127.0.0.1`，需要从其他机器访问时可单独配置 WebUI 的监听地址。`doctor` 输出缺失的准备步骤，`up` 直接使用已安装的依赖和权重。

## 启动与就绪

1. 预检本模式需要的虚拟环境、前端产物、端口、权重、媒体权限和输出目录。离线模式用对应的 Python 检查 IndexTTS 2.5、PyAV、LatentSync 和 CUDA 环境。本地素材模式检查 OpenTalking 能否写入 SQLite 和媒体目录，远程素材模式带上实际凭据请求 LiveTalk 的 `GET /digital-human/api/avatar/retrieve`。
2. 先启动 OmniRT 视频与配音进程。视频服务读取 `/readyz` 的 JSON `ok`，并通过 `/openapi.json` 检查 LatentSync 路由已注册。配音服务读取 `/v1/text2audio/health` 的 JSON `ok`，并调用一次 `POST /v1/text2audio/warmup` 确认模型能加载。当前 IndexTTS 的健康状态主要反映模型、配置和参考音频文件是否存在。当前 LatentSync 按请求加载，所以视频服务就绪后仍需在验收时实际提交短片。
3. 启动 `opentalking-unified`，检查 `/healthz`。离线模式再请求 `/offline-video/livetalk/avatars`，确认返回 `latentsync` 和可用素材。启动 WebUI 后经 Vite 请求 `/api/healthz`，验证页面使用了正确的 API 端口。所有必要服务就绪后打印 URL 和各服务日志位置。

实时模式接入时，另检查 `/v1/audio2video/models` 中所选模型的 `connected` 状态。实时驱动连通和 LLM/STT/TTS 可用性分别报告，便于定位对话链路问题。

## 进程与故障处理

- 在 `apps/cli` 复用现有 `opentalking` 入口。用一个后台管理进程启动各服务的前台入口，跟踪进程组、日志和状态。原有 quickstart 脚本可逐步共用底层启动参数。由同一个入口负责启停，可以避免旧脚本各自脱离终端后产生的跨服务回滚问题。
- 按实例保存状态和日志，例如 `run/stack/default/` 和 `logs/stack/default/`。在同一把实例锁下处理启停。同配置重复 `up` 返回当前状态。端口已被其他进程占用，或同一实例使用不同配置时，报出冲突并退出。
- 启动超时或中途退出时，按依赖逆序回收本轮已启动的进程组，保留日志并返回非零退出码。`down` 通过管理进程停止它拥有的子进程。LiveTalk 和远程 OmniRT 只参与探测。日志和状态中隐藏凭据。

## 实现顺序与验收

1. 实现 CLI、配置解析和进程管理，先用 `mock` 验证 `up`、`status`、`logs`、`down`，覆盖重复启动、端口冲突以及后一个服务启动失败时的回滚。
2. 接入 `offline`，在 CUDA 环境用现成的有效素材完成一次实际链路。打开 Studio，选择已有音色生成一条配音，将音频和已有动作编入时间线，生成、预览并下载短片。验证 OpenTalking 写入混音后，OmniRT 能按音频 ID 立即读取。再次启动只需原来的一条命令。
3. 复用同一套生命周期管理接入实时模式。首个模型用 QuickTalk CUDA，之后可按现有部署方式接入 FlashTalk 等后端。待离线启动链路稳定后，再单独考虑服务器开机启动。
