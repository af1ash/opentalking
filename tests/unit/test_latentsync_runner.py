from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from opentalking.latentsync_runner import configuration, run_latentsync
from opentalking.video_creation import VideoCreationService


def setup_runner(tmp_path: Path, code: str):
    project = tmp_path / "Latent Sync"
    (project / "scripts").mkdir(parents=True)
    (project / "scripts/__init__.py").touch()
    (project / "scripts/inference.py").write_text(code)
    (project / "configs").mkdir()
    (project / "configs/unet.yaml").write_text("{}")
    (project / "checkpoints").mkdir()
    (project / "checkpoints/latentsync_unet.pt").touch()
    settings = SimpleNamespace(latentsync_project_dir=str(project), latentsync_python=sys.executable)
    work = tmp_path / "job directory"
    work.mkdir()
    video, audio, output = (work / name for name in ("video.mp4", "audio.wav", "result.mp4"))
    video.touch()
    audio.touch()
    return settings, dict(video=video, audio=audio, output=output, work_dir=work)


async def test_cli_arguments_and_output(tmp_path):
    settings, kwargs = setup_runner(tmp_path, '''import sys,json
from pathlib import Path
args=sys.argv[1:]
Path(args[args.index('--video_out_path')+1]).write_bytes(b'video')
print(json.dumps(args))
''')
    await run_latentsync(settings, **kwargs)
    assert kwargs['output'].read_bytes() == b'video'
    args = json.loads((kwargs['work_dir'] / 'inference.log').read_text())
    assert args[args.index('--video_path') + 1] == str(kwargs['video'])
    assert args[args.index('--temp_dir') + 1] == str(kwargs['work_dir'] / 'temp')


@pytest.mark.parametrize('code, message', [("raise SystemExit(2)", "exit 2"), ("pass", "without an output")])
async def test_failed_or_missing_output(tmp_path, code, message):
    settings, kwargs = setup_runner(tmp_path, code)
    with pytest.raises(RuntimeError, match=message):
        await run_latentsync(settings, **kwargs)


async def test_timeout_terminates_process(tmp_path):
    settings, kwargs = setup_runner(tmp_path, "import time; time.sleep(60)")
    settings.latentsync_timeout_sec = .1
    with pytest.raises(TimeoutError):
        await run_latentsync(settings, **kwargs)


@pytest.mark.skipif(os.name != 'posix', reason='POSIX process group cancellation')
async def test_cancel_kills_child_and_unlocks_queue(tmp_path):
    settings, kwargs = setup_runner(tmp_path, '''import os,time
from pathlib import Path
Path('pid').write_text(str(os.getpid()))
time.sleep(60)
''')
    task = asyncio.create_task(run_latentsync(settings, **kwargs))
    pid_path = Path(settings.latentsync_project_dir) / 'pid'
    for _ in range(100):
        if pid_path.exists():
            break
        await asyncio.sleep(.02)
    assert pid_path.exists()
    pid = int(pid_path.read_text())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    script = Path(settings.latentsync_project_dir) / 'scripts/inference.py'
    script.write_text("import sys\nfrom pathlib import Path\na=sys.argv\nPath(a[a.index('--video_out_path')+1]).write_bytes(b'ok')")
    await run_latentsync(settings, **kwargs)


def test_missing_configuration():
    with pytest.raises(ValueError, match='PROJECT_DIR'):
        configuration(SimpleNamespace())


async def test_video_creation_registers_export_and_cleans_workdir(tmp_path, monkeypatch):
    avatar = tmp_path / 'avatars/anchor'
    avatar.mkdir(parents=True)
    (avatar / 'source.mp4').touch()
    settings = SimpleNamespace(exports_dir=str(tmp_path / 'exports'))
    async def fake_run(settings, **kwargs):
        writer = cv2.VideoWriter(str(kwargs['output']), cv2.VideoWriter_fourcc(*'mp4v'), 25, (64, 48))
        writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
        writer.release()
    monkeypatch.setattr('opentalking.latentsync_runner.run_latentsync', fake_run)
    monkeypatch.setattr('opentalking.video_creation._avatar_manifest_metadata', lambda _: {})
    result = await VideoCreationService(settings)._create_latentsync(
        avatar_path=avatar, avatar_id='anchor', pcm=np.zeros(16000, dtype=np.int16),
        title='test', source='upload', composition=None, chunk_sink=None,
    )
    assert result['status'] == 'done'
    assert result['export_video']['model'] == 'latentsync'
    assert result['export_video']['download_url']
    assert not list((tmp_path / 'exports/video_creation_jobs').iterdir())


async def test_missing_reference_video(tmp_path, monkeypatch):
    monkeypatch.setattr('opentalking.video_creation._avatar_manifest_metadata', lambda _: {})
    with pytest.raises(ValueError, match='reference video'):
        await VideoCreationService(SimpleNamespace())._create_latentsync(
            avatar_path=tmp_path, avatar_id='anchor', pcm=np.zeros(1),
            title='', source='upload', composition=None, chunk_sink=None,
        )


async def test_failure_cleans_job_directory(tmp_path, monkeypatch):
    (tmp_path / 'source.mp4').touch()
    monkeypatch.setattr('opentalking.video_creation._avatar_manifest_metadata', lambda _: {})
    async def fail(*args, **kwargs):
        raise RuntimeError('failed')
    monkeypatch.setattr('opentalking.latentsync_runner.run_latentsync', fail)
    exports = tmp_path / 'exports'
    with pytest.raises(RuntimeError, match='failed'):
        await VideoCreationService(SimpleNamespace(exports_dir=str(exports)))._create_latentsync(
            avatar_path=tmp_path, avatar_id='anchor', pcm=np.zeros(1),
            title='', source='upload', composition=None, chunk_sink=None,
        )
    assert not list((exports / 'video_creation_jobs').iterdir())
