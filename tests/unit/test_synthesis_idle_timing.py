from __future__ import annotations

import asyncio
from types import SimpleNamespace

import numpy as np
import pytest

from opentalking.pipeline.speak.synthesis_runner import FlashTalkRunner


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> FlashTalkRunner:
    monkeypatch.setenv("AV_OFFSET_MS", "0")
    instance = object.__new__(FlashTalkRunner)
    instance.program = None
    instance.webrtc = SimpleNamespace(
        draining=False,
        video=SimpleNamespace(_queue=asyncio.Queue()),
        audio=SimpleNamespace(_queue=asyncio.Queue(), _buffer=np.empty(0, dtype=np.int16)),
    )
    instance.flashtalk = SimpleNamespace(fps=25)
    instance.model_type = "feathertalk"
    instance._quicktalk_idle_video = None
    instance._idle_frames = [np.zeros((2, 2, 3), dtype=np.uint8)]
    instance._idle_playback_indices = [0]
    instance._idle_frame_idx = 0
    instance._last_frame = instance._idle_frames[0]
    instance._reference_frame = instance._last_frame
    instance._av_ts_ms = 56000.0
    instance._speech_media_active = False
    instance._media_clock_started = True
    instance.session_id = "idle-timing"
    return instance


@pytest.mark.asyncio
async def test_idle_clock_continues_after_speech(runner: FlashTalkRunner) -> None:
    await runner._idle_tick()
    first = runner.webrtc.video._queue.get_nowait()
    await runner._idle_tick()
    second = runner.webrtc.video._queue.get_nowait()
    assert first.timestamp_ms == 56000.0
    assert second.timestamp_ms == 56040.0
    assert runner._av_ts_ms == 56080.0


@pytest.mark.asyncio
@pytest.mark.parametrize("pending", ["video", "audio", "audio_buffer"])
async def test_idle_preserves_pending_speech_tail(runner: FlashTalkRunner, pending: str) -> None:
    tail = object()
    if pending == "audio_buffer":
        runner.webrtc.audio._buffer = np.ones(160, dtype=np.int16)
    else:
        getattr(runner.webrtc, pending)._queue.put_nowait(tail)
    await runner._idle_tick()
    assert runner._av_ts_ms == 56000.0
    assert runner._idle_frame_idx == 0
    if pending != "audio_buffer":
        assert getattr(runner.webrtc, pending)._queue.get_nowait() is tail
    assert runner.webrtc.video._queue.empty()
    if pending == "audio_buffer":
        runner.webrtc.audio._buffer = np.empty(0, dtype=np.int16)
    await runner._idle_tick()
    assert runner.webrtc.video._queue.get_nowait().timestamp_ms == 56000.0


@pytest.mark.asyncio
async def test_idle_does_not_accumulate_when_video_sender_is_behind(runner: FlashTalkRunner) -> None:
    for _ in range(100):
        await runner._idle_tick()
    assert runner.webrtc.video._queue.qsize() == 1
    assert runner._av_ts_ms == 56040.0


@pytest.mark.asyncio
async def test_idle_keeps_speech_av_offset(runner: FlashTalkRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AV_OFFSET_MS", "80")
    await runner._idle_tick()
    assert runner.webrtc.video._queue.get_nowait().timestamp_ms == 56080.0
    assert runner._av_ts_ms == 56040.0


@pytest.mark.asyncio
async def test_initial_still_and_idle_use_one_clock(runner: FlashTalkRunner) -> None:
    runner._av_ts_ms = 0.0
    await runner._queue_initial_video_frame()
    assert runner.webrtc.video._queue.get_nowait().timestamp_ms == 0.0
    await runner._idle_tick()
    assert runner.webrtc.video._queue.get_nowait().timestamp_ms == 40.0


@pytest.mark.asyncio
async def test_speech_tail_then_idle_keep_one_paced_timeline(runner: FlashTalkRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    import opentalking.providers.rtc.aiortc.adapter as rtc
    from opentalking.core.types.frames import VideoFrameData

    clock = [1000.0]
    sleeps = []

    async def sleep(delay):
        sleeps.append(delay)
        clock[0] += delay

    namespace = dict(vars(asyncio))
    namespace["sleep"] = sleep
    monkeypatch.setattr(rtc, "asyncio", SimpleNamespace(**namespace))
    monkeypatch.setattr(rtc, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    runner.webrtc = rtc.WebRTCSession(fps=25.0, mode="buffered")
    runner._av_ts_ms = 120.0
    for ts in (0, 40, 80):
        await runner.webrtc.video.put(VideoFrameData(runner._last_frame, 2, 2, ts))
    await runner._idle_tick()
    assert runner.webrtc.video._queue.qsize() == 3
    frames = [await runner.webrtc.video.recv() for _ in range(3)]
    for _ in range(3):
        await runner._idle_tick()
        frames.append(await runner.webrtc.video.recv())
    assert [frame.pts for frame in frames] == [0, 40, 80, 120, 160, 200]
    assert sleeps == pytest.approx([0.04] * 5)
