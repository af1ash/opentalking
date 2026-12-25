# 视频创作（视频制作）

“视频创作”也可以理解为“视频制作”。它用于生成一段可下载的数字人口播视频。它和“实时对话”不同：用户先选择数字人形象、音频来源和生成模型，服务端完成离线生成后，把结果保存到导出视频资产库。当前 WebUI 顶部标签显示为“视频创作”。

如果需要在视频生成过程中同步发布 RTMPS 并在浏览器中播放画面和声音，请阅读[视频创作边生成边发布 RTMPS 用户手册](./video-creation-rtmps.md)。

## 离线视频制作

离线视频制作默认从 OpenTalking 服务端的 `./data/db.sqlite3` 读取形象、动作、音色和情绪参考。将 LiveTalk 的 SQLite 文件和它引用的媒体目录复制到 `data/`，保留原有相对路径。可用 `OPENTALKING_LIVETALK_SQLITE_PATH` 指定数据库位置。封面、预览和试听从本地媒体读取，默认以数据库所在目录为根，可用 `OPENTALKING_LIVETALK_MEDIA_ROOT` 指定。目录沿用 LiveTalk 的素材 ID。

要让离线工作台从 LiveTalk HTTP API 获取素材，在 OpenTalking API 服务的 `.env` 中设置以下变量并重启服务。

```dotenv
OPENTALKING_OFFLINE_VIDEO_CATALOG_SOURCE=livetalk
OPENTALKING_LIVETALK_BASE_URL=http://127.0.0.1:18000
# LiveTalk 启用接口鉴权时设置
# OPENTALKING_LIVETALK_API_TOKEN=
```

形象、动作、音色和情绪参考的列表以及预览由 OpenTalking 转发。设为 `local` 可使用本地 SQLite。API 客户端可用 `?source=local` 或 `?source=livetalk` 为单次查询指定来源。`OPENTALKING_OFFLINE_VIDEO_BACKEND` 继续单独控制配音和视频生成后端。

离线视频制作默认由 LiveTalk 生成配音和口型视频。旧客户端提交 OpenTalking 形象 ID 时，可通过 `OPENTALKING_LIVETALK_AVATAR_IDS` 配置映射，或按唯一同名匹配。

LiveTalk 口型视频支持 MuseTalk 和 LatentSync，并保存到 OpenTalking 资产库。选用本地素材时，OpenTalking 将混音写入 SQLite 和媒体目录，LiveTalk 渲染服务需读取同一套数据。选用 LiveTalk 素材时，OpenTalking 通过 `POST /digital-human/api/audio/upload` 上传混音。参考视频、QuickTalk 双人对话和 RTMPS 发布沿用 OpenTalking 的对应接口。音色旁的播放按钮使用当前素材来源提供的样本。文本卡片的试听和生成使用配音接口。


要将两种生成任务切换到 OmniRT，在 **OpenTalking API 服务**的 `.env` 中设置以下变量并重启服务。

```dotenv
OPENTALKING_OFFLINE_VIDEO_BACKEND=omnirt
OPENTALKING_OFFLINE_VIDEO_OMNIRT_ENDPOINT=http://127.0.0.1:9000
# IndexTTS 通过独立端口运行时取消下一行注释
# OPENTALKING_OFFLINE_VIDEO_OMNIRT_TTS_URL=http://127.0.0.1:9012/v1/text2audio/indextts
# OmniRT 已启用 API Key 时设置
# OMNIRT_API_KEY=
```

离线专用地址优先于 `OMNIRT_ENDPOINT`。使用 `--mock` 或本地实时模型启动时，离线生成仍可读取 `.env` 中的 OmniRT 地址。OmniRT 模式下，配音使用 IndexTTS，成片使用 LatentSync。两个 OmniRT 进程通过 `OMNIRT_LIVETALK_SQLITE_PATH` 和 `OMNIRT_LIVETALK_MEDIA_ROOT` 读取对应素材库。使用本地素材时，OpenTalking 需要对这套 SQLite 和媒体目录有写权限，以保存混音和成片。需要调整语速时，IndexTTS 服务须加载 2.5。将 `OPENTALKING_OFFLINE_VIDEO_BACKEND` 设为 `livetalk` 可使用 LiveTalk 的 MuseTalk 和 LatentSync。

打开顶部的「离线视频制作」，选择数字人形象。点击「形象动作素材」中的动作名称，片段会依次追加到目标视频轨。也可以导入本地动作视频。

在「音频制作」中输入口播文本并选择音色，点击「生成口播并加入音轨」。音频会追加到独立音轨。点击「播放时间线」可同时预览动作和口播，拖动播放头可定位，拖动片段可调整它与口播的对齐位置。动作视频的原声默认静音。

当前编排仅保留在此次编辑中。视频轨上有动作时，切换形象需要确认清空两条视频轨。选择「否」会保留当前形象和动作，选择「是」会切换形象并保留音频轨。

## 适合什么场景

视频创作适合：

- 商品讲解、课程口播、新闻播报等需要导出成文件的场景。
- 先上传一段录好的音频，再让数字人生成对应口播视频。
- 先输入口播文本，由 TTS 生成音频，再生成数字人视频。
- 先复刻音色，再用复刻音色生成一段口播视频。

它不适合实时问答，也不会进入 LLM / STT / WebRTC 实时会话链路。

![视频创作页面：选择 source、音频来源和生成模型。](../../../assets/images/usage/webui/video-creation.png)

*视频创作页面：左侧选择数字人形象，中间配置离线生成，右侧预览生成结果。*

## 前置条件

你需要先启动 OpenTalking，并确保要使用的 talking-head 模型可用：

- `quicktalk`：适合轻量实时或准实时口播生成。
- `wav2lip`：适合对已有音频做口型同步。
- `fasterliveportrait`：适合需要贴回原图、动作幅度参数和更细粒度表情控制的视频生成。

第一次验证可以先用 Mock 模式打开 WebUI 熟悉界面，但真正生成视频需要对应模型后端可用。

## 页面组成

### Source

左侧 Source 区用于选择视频中的数字人形象。你可以直接选择已有 Avatar，也可以点击“上传图片”创建新的图片形象。

上传图片时，建议使用清晰正脸或半身图。上传后会加入当前形象库，并自动成为可选 source。

### Offline Generation

中间区域负责生成配置：

- “生成模型”：选择当前后端已连接的 talking-head 模型，例如 `quicktalk`、`wav2lip` 或 `fasterliveportrait`。
- “标题”：生成后写入导出视频资产库的名称。
- “音频来源”：决定视频口播音频来自哪里。

音频来源有三种：

- “上传音频”：上传已有 `wav`、`mp3`、`m4a`、`webm` 等音频文件。
- “文本合成”：输入口播文本，使用当前 TTS Provider 和 voice 合成音频。
- “复刻音色”：先录制或上传样本音频创建新 voice，再用该 voice 合成口播。

文本合成和复刻音色都建议先点击“试听口播”，确认声音、语速和文本没有问题后再生成视频。

### Result

右侧 Result 区在生成完成后展示视频预览、下载按钮和资产库入口。生成结果会保存到导出视频资产库，后续可以在“资产库”工作流中查看、下载或删除。

## 操作步骤

1. 打开 WebUI，顶部切到“视频创作”。
2. 在左侧选择一个 Avatar；如果要使用新形象，点击“上传图片”。
3. 在中间选择当前后端可用的生成模型。
4. 填写标题。
5. 选择音频来源。
6. 如果使用文本合成或复刻音色，先试听口播。
7. 点击“生成并保存”。
8. 在右侧预览结果，或点击“去资产库查看”。

## 音频来源怎么选

### 上传音频

适合已有录音、已经剪辑好的旁白、或外部 TTS 生成的音频。上传前建议控制音频长度，先用短音频验证模型链路。

### 文本合成

适合快速生成口播。你只需要输入文案，选择 TTS Provider 和音色。当前试听和生成都使用同一套 TTS 配置。

### 复刻音色

适合需要固定品牌音色或主播音色的场景。复刻成功后，WebUI 会把新 voice 应用到当前视频创作流程。

## 常见问题

### 生成模型不可选

说明当前后端没有暴露对应模型。检查启动命令中的 `--backend`、`--model`，确认 OmniRT / local runtime 是否已启动，也可以先访问 `/models` 查看 connected 状态。

### 上传音频后生成失败

检查音频格式、文件大小和服务端日志。若不确定是不是音频问题，先换一段 3-5 秒的 `wav` 文件验证。

### 文本合成试听失败

检查 TTS Provider Key、voice 标识和网络访问。云端 TTS 失败通常不会进入 talking-head 生成阶段。

### 生成后右侧没有预览

先看页面错误提示，再检查 API 日志。生成成功但无法播放时，确认浏览器支持返回视频的编码格式。

## 离线视频制作模块

工作台适应浏览器的可视区域。宽屏下时间线占工作区下半部分，轨道随可用高度调整。屏幕较窄或窗口较矮时，可在视频预览、音频生成、视频素材和时间线之间切换。超出显示区域的内容可在对应面板内滚动。

顶部新增“离线视频制作”，原“视频创作”入口继续保留。在右侧「视频素材」的「数字人」标签页选择形象和动作素材。形象与动作列表使用配置的素材来源。

中间画布用于预览，底部时间线用于编排。视频预览右上角提供画幅、分辨率和预览播放按钮，右侧「画面构图」标签页用于调整背景和人物位置。文本卡片的播放按钮生成音频供试听。「全部生成音频」和单条重新生成会将配音及素材记录加入时间线。在时间线工具栏选择生成模型并点击「生成与保存」，即可使用时间线音轨生成视频素材。空音轨会提示先生成或导入音频。生成完成后，「生成与保存」旁的「加入时间线」「下载」「资料库」按钮可用，页面右下角会提示已保存。

新建离线视频项目默认使用 9:16 画幅、2K 分辨率、LatentSync 生成模型和 MP4 格式。形象的原分辨率低于 2K 时，使用该形象支持的最高分辨率。时间线工具栏的「生成模型」右侧可选 MOV、MKV 或 MP4。重新编辑已保存的项目时会恢复已保存的设置。

每张文本卡片可独立设置语速系数和情绪权重。新卡片的情绪权重默认为 0，情绪参考默认选「无」。这些参数会用于试听、单条重新生成和全部生成音频。使用 IndexTTS 2.5 时，语速系数越大，生成的语音越长。

「生成与保存」会将编辑配置和成片放在同一导出目录。配置保存在 `project.json`，生成的配音和本地导入素材保存在 `project-media`。在资料库的「导出视频」中点击「编辑」，可恢复数字人、模型、配音文本和参数、构图、画幅、分辨率及时间线。刷新离线编辑器会重新加载当前成片对应的已保存配置。

时间线提供两个视频轨道和一个音频轨道，同轨素材默认依次排列，支持以下编辑操作：

- 拖动片段主体调整开始位置，视频可在两个视频轨道之间移动，音频保留在音频轨道。
- 拖动片段左右边缘裁剪或恢复源素材，不能超出素材时长；切换“边缘操作”为“变速拉伸”，可保持源入点、出点并改变播放速度（0.1×–8×）。
- 点击标尺或空白轨道定位播放头，选中片段后点击“在播放头切割”或按 `S`，切割后的两段从对应源时间连续播放。
- 使用缩放滑杆放大时间线；开启吸附后，移动片段会吸附到播放头或同轨片段边缘，按住 `Shift` 拖动可临时关闭吸附。
- 在时间线标尺左侧可选择 24、30 或 50 fps，默认 24 fps。切换帧率会更新编辑步长和导出帧率，片段仍按原有时间位置排列。方向键按一帧微调，`Shift` 加方向键按一秒微调，`Delete` 删除，`Ctrl/⌘ Z` 撤销，`Ctrl/⌘ Shift Z` 重做。一次拖动只产生一条撤销记录。

重叠时，视频 2 覆盖视频 1。视频原声静音，音频轨道独立播放。切换形象时，若视频轨上有动作，需先确认清空视频轨。音频轨会保留。点击「生成与保存」会把当前编辑快照作为 [`timeline`](../../docs/api/index.md#离线视频时间线) 连同混合音频提交给 OpenTalking，再由配置的生成后端渲染。输出仍是根据音轨生成的口型视频。媒体格式需要浏览器支持。

当素材来源设为 `livetalk` 时，形象和动作目录分别来自 LiveTalk 的 `GET /digital-human/api/avatar/retrieve` 和 `GET /digital-human/api/framesequence/retrieve?avatar_id=<UUID>&isstatic=false`。卡片先显示静态封面，点击动作封面才请求播放视频。添加动作时优先复用列表里的时长，缺少时长才读取视频元数据。封面和视频均由 OpenTalking 转发。

时间线交互参考本地 omniclip 的片段拖动、源素材裁剪与切割模型，适配为 React 组件；上游 MIT 许可保存在 `apps/web/third_party/omniclip.LICENSE`。

离线口播支持通过独立子进程运行 [LatentSync](../../model-support/models/latentsync.md)，需配置其 Python 环境和参考视频。
