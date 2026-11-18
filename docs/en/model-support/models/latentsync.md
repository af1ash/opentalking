# LatentSync offline speech video

For deployments with an existing LatentSync environment. OpenTalking launches
`python -u -m scripts.inference` using a separate Python environment. It does not
load the model in the API process or register a realtime synthesis backend.

## Configuration

Install LatentSync dependencies and CUDA weights separately and verify that its
CLI can generate a video. The integration targets the CLI version accepting
`--model_dir`. In OpenTalking's root `.env`, set deployment paths:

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

Settings reads `OPENTALKING_` environment variables and `.env`. Use absolute project
and Python paths; other paths can be relative to the LatentSync project root.
File checks do not guarantee complete weights or a working CUDA environment.

## Usage

The avatar needs `source.mp4`, `reference.mp4` or `idle.mp4`, or an asset-relative
`metadata.source_video` / `metadata.video_path` in its manifest. Prepare a reference
video first for image-only avatars. LatentSync modifies lip motion rather than
creating body motion from an image.

Select **LatentSync (offline)** in the existing offline speech video workspace,
upload audio or configure TTS text/voice, and generate. The frontend submits an
async job, polls it and exposes the exported video for preview/download. The stop
button also cancels offline jobs.

The existing `POST /video-creation/jobs` accepts `model=latentsync` and
`audio_source=upload|tts_text|voice_clone`; prefer `execution_mode=async`.
Composition settings are applied after lip sync. Reference-video generation,
duo dialogue and `wait_for_rtmps=true` are rejected. There are no realtime chunks.

Each API process serializes LatentSync jobs. Timeout starts when a subprocess is
launched. On Linux/macOS, cancellation and timeout terminate the process group,
including FFmpeg children that inherit it. Temporary files are cleaned up. Each
job reloads model weights. Use one API worker per GPU; queues and job state are
in-process and are not restored after restart.

Failure log tails are forwarded to server logs before the temporary directory is
deleted. Tests use a stand-in CLI; real CUDA inference and output quality require
validation in the deployment environment.
