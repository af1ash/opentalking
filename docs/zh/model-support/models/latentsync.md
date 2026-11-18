# LatentSync 离线口播

面向已准备 LatentSync 环境的部署者。OpenTalking 调用独立 Python 子进程执行
`python -u -m scripts.inference`，不在 API 进程内加载模型，也不注册为实时合成 backend。

## 配置

先在 LatentSync 项目内安装依赖、准备 CUDA 和权重，并确认其 `scripts/inference.py`
可以独立生成视频。当前参数适配包含 `--model_dir` 的 CLI 版本。
在 OpenTalking 根目录的 `.env` 中设置（路径替换为实际部署路径）：

```dotenv
OPENTALKING_LATENTSYNC_PROJECT_DIR=/srv/LatentSync
OPENTALKING_LATENTSYNC_PYTHON=/srv/LatentSync/.venv/bin/python
OPENTALKING_LATENTSYNC_UNET_CONFIG_PATH=configs/unet.yaml
OPENTALKING_LATENTSYNC_CHECKPOINT_PATH=checkpoints/latentsync_unet.pt
OPENTALKING_LATENTSYNC_MODEL_DIR=checkpoints
OPENTALKING_LATENTSYNC_TIMEOUT_SEC=1800
OPENTALKING_LATENTSYNC_INFERENCE_STEPS=20
OPENTALKING_LATENTSYNC_GUIDANCE_SCALE=1.0
OPENTALKING_LATENTSYNC_SEED=1247
```

配置由 `Settings` 的 `OPENTALKING_` 环境变量或 `.env` 读取。
project 和 Python 使用绝对路径；其余模型路径可以相对于 LatentSync 项目根目录。
服务会检查入口、配置、checkpoint 和模型目录是否存在，但不保证权重完整或 CUDA 可用。

## 使用

数字人必须有视频：将 `source.mp4`、`reference.mp4` 或 `idle.mp4` 放在该资产目录，
或通过 manifest 的 `metadata.source_video` / `metadata.video_path` 指定目录内的相对路径。
图片资产需要先准备参考视频，模型不会从图片生成身体动作。

在“视频制作 → 离线数字人口播”选择 **LatentSync（离线）**，上传音频或配置 TTS 文本/音色，
点击生成。前端自动提交异步任务、轮询状态，完成后可预览、下载并在资产库查看。
生成时可点击“停止生成”取消，停止按钮也适用于纯离线任务。

API 沿用 `POST /video-creation/jobs`：`model=latentsync`、
`audio_source=upload|tts_text|voice_clone`，推荐 `execution_mode=async`。
音频、TTS、导出查询和下载参数与原接口相同。构图配置在口型视频生成后应用。
不支持 `reference_video`、双人对话或 `wait_for_rtmps=true`；没有实时媒体分块。

每个 API 进程同时执行一个 LatentSync 子进程，其他任务等待；超时从子进程启动开始计算。
取消和超时在 Linux/macOS 结束整个进程组（包括继承进程组的 FFmpeg），任务目录随后清理。
每次任务重新加载模型；多 API worker 的队列不共享，部署单张 GPU 时应只运行一个 API worker。
任务状态沿用内存管理器，重启不会恢复任务。

日志写入任务临时目录，失败时末尾日志记录到 OpenTalking 服务日志，临时目录清理后不保留完整日志。
集成测试使用替身 CLI 验证进程生命周期；真实模型质量、耗时和 CUDA 推理需要在部署环境验证。
