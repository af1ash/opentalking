"""Isolated CLI runner for offline LatentSync video creation."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import signal
import weakref
from pathlib import Path

log = logging.getLogger(__name__)
_locks: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def configuration(settings: object) -> tuple[Path, str, Path, Path, Path]:
    raw = str(getattr(settings, "latentsync_project_dir", "") or "").strip()
    if not raw:
        raise ValueError("LatentSync is not configured: set OPENTALKING_LATENTSYNC_PROJECT_DIR")
    project = Path(raw).expanduser().resolve()
    python = str(getattr(settings, "latentsync_python", "") or "").strip()
    if not python:
        raise ValueError("set OPENTALKING_LATENTSYNC_PYTHON to LatentSync's Python executable")
    executable = shutil.which(python)
    if executable is None:
        raise ValueError("LatentSync Python executable was not found")

    def resolve(name: str, default: str) -> Path:
        path = Path(str(getattr(settings, name, default) or default)).expanduser()
        return (path if path.is_absolute() else project / path).resolve()

    config = resolve("latentsync_unet_config_path", "configs/unet.yaml")
    checkpoint = resolve("latentsync_checkpoint_path", "checkpoints/latentsync_unet.pt")
    models = resolve("latentsync_model_dir", "checkpoints")
    for path in (project / "scripts/inference.py", config, checkpoint):
        if not path.is_file():
            raise ValueError(f"LatentSync required file not found: {path}")
    if not models.is_dir():
        raise ValueError("LatentSync model directory was not found")
    return project, executable, config, checkpoint, models


async def terminate_process(proc: asyncio.subprocess.Process) -> None:
    # Kill the group even if the Python parent exited while ffmpeg is still alive.
    def send(sig: int) -> None:
        try:
            if os.name == "posix":
                os.killpg(proc.pid, sig)
            elif proc.returncode is None:
                proc.kill() if sig == signal.SIGKILL else proc.terminate()
        except ProcessLookupError:
            pass

    send(signal.SIGTERM)
    try:
        await asyncio.wait_for(proc.wait(), 5)
    except asyncio.TimeoutError:
        pass
    finally:
        send(signal.SIGKILL)
        await proc.wait()


async def run_latentsync(settings: object, *, video: Path, audio: Path, output: Path, work_dir: Path) -> None:
    project, python, config, checkpoint, models = configuration(settings)
    timeout = float(getattr(settings, "latentsync_timeout_sec", 1800))
    if timeout <= 0:
        raise ValueError("latentsync_timeout_sec must be positive")
    loop = asyncio.get_running_loop()
    lock = _locks.setdefault(loop, asyncio.Lock())
    async with lock:
        command = [
            python, "-u", "-m", "scripts.inference",
            "--unet_config_path", str(config), "--inference_ckpt_path", str(checkpoint),
            "--model_dir", str(models), "--video_path", str(video.resolve()),
            "--audio_path", str(audio.resolve()), "--video_out_path", str(output.resolve()),
            "--temp_dir", str((work_dir / "temp").resolve()),
            "--inference_steps", str(getattr(settings, "latentsync_inference_steps", 20)),
            "--guidance_scale", str(getattr(settings, "latentsync_guidance_scale", 1.0)),
            "--seed", str(getattr(settings, "latentsync_seed", 1247)),
        ]
        # Stream output directly to a per-job log, avoiding pipe deadlocks and
        # unbounded in-memory logs. Preserve a bounded error tail for diagnostics.
        log_path = work_dir / "inference.log"
        env = os.environ.copy()
        env.pop("PYTHONHOME", None)
        env.pop("PYTHONPATH", None)
        with log_path.open("wb") as logfile:
            proc = await asyncio.create_subprocess_exec(
                *command, cwd=project, env=env,
                stdout=logfile, stderr=asyncio.subprocess.STDOUT,
                start_new_session=os.name == "posix",
            )
            log.info("LatentSync started pid=%s", proc.pid)
            try:
                await asyncio.wait_for(proc.wait(), timeout)
            finally:
                await terminate_process(proc)
        if proc.returncode != 0:
            with log_path.open("rb") as logfile:
                logfile.seek(max(0, log_path.stat().st_size - 4000))
                tail = logfile.read().decode("utf-8", errors="replace")
            log.error("LatentSync failed code=%s: %s", proc.returncode, tail)
            raise RuntimeError(f"LatentSync inference failed (exit {proc.returncode}); see server logs")
        if not output.is_file() or output.stat().st_size == 0:
            raise RuntimeError("LatentSync finished without an output video")
