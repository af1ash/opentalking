from __future__ import annotations

import numpy as np
import pytest

import opentalking.providers.rtc.aiortc.adapter as aiortc_adapter
from opentalking.core.types.frames import VideoFrameData
from opentalking.providers.rtc.aiortc.adapter import WebRTCSession


def test_buffered_reset_clocks_resets_timeline_without_rewinding_pts() -> None:
    session = WebRTCSession(fps=25.0, sample_rate=16000, mode="buffered")
    try:
        session.video._timeline_start = 12.3
        session.video._timeline_base_ms = 480.0
        session.video._prev_source_ts_ms = 440.0
        session.video._next_pts_ms = 960
        session.audio._start_time = 45.6
        session.audio._clock_start_pts = 32000
        session.audio._next_pts = 32640

        session.reset_clocks()

        assert session.video._timeline_start is None
        assert session.video._timeline_base_ms is None
        assert session.video._prev_source_ts_ms is None
        assert session.video._next_pts_ms == 960
        assert session._shared_clock.start_time is None
        assert session.audio._start_time is None
        assert session.audio._clock_start_pts == 32640
        assert session.audio._next_pts == 32640
    finally:
        session._put_close_sentinel(session.video._queue)
        session._put_close_sentinel(session.audio._queue)


@pytest.mark.asyncio
async def test_buffered_reset_clock_anchors_to_first_media(monkeypatch: pytest.MonkeyPatch) -> None:
    session = WebRTCSession(fps=25.0, sample_rate=16000, mode="buffered")
    monkeypatch.setattr(aiortc_adapter.time, "monotonic", lambda: 200.0)
    try:
        session.reset_clocks()

        assert session._shared_clock.start_time is None

        await session.video.put(
            VideoFrameData(
                data=np.zeros((4, 4, 3), dtype=np.uint8),
                width=4,
                height=4,
                timestamp_ms=0.0,
            )
        )
        await session.video.recv()

        assert session._shared_clock.start_time == 200.0
    finally:
        session._put_close_sentinel(session.video._queue)
        session._put_close_sentinel(session.audio._queue)


def test_clear_media_queues_drops_buffered_audio_and_video_without_rewinding_pts() -> None:
    session = WebRTCSession(fps=25.0, sample_rate=16000, mode="buffered")
    try:
        session.video._queue.put_nowait(
            VideoFrameData(
                data=np.zeros((4, 4, 3), dtype=np.uint8),
                width=4,
                height=4,
                timestamp_ms=120.0,
            )
        )
        session.audio._queue.put_nowait(np.ones((320,), dtype=np.int16))
        session.audio._buffer = np.ones((160,), dtype=np.int16)
        session.audio._next_pts = 640
        session.audio._start_time = 1.23
        session.audio._seen_audio = True

        session.clear_media_queues()

        assert session.video._queue.qsize() == 0
        assert session.audio._queue.qsize() == 0
        assert session.audio._buffer.size == 0
        assert session.audio._next_pts == 640
        assert session.audio._start_time == 1.23
        assert session.audio._seen_audio is True
    finally:
        session._put_close_sentinel(session.video._queue)
        session._put_close_sentinel(session.audio._queue)


def test_legacy_reset_clocks_rewinds_per_utterance_timeline() -> None:
    session = WebRTCSession(fps=25.0, sample_rate=16000, mode="legacy")
    try:
        session.video._frame_count = 12
        session.audio._timestamp = 32000

        session.reset_clocks()

        assert session.video._frame_count == 0
        assert session.audio._timestamp == 0
    finally:
        session._put_close_sentinel(session.video._queue)
        session._put_close_sentinel(session.audio._queue)


class _VideoClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    async def sleep(self, delay: float) -> None:
        self.sleeps.append(delay)
        self.now += delay


def _patch_video_clock(monkeypatch: pytest.MonkeyPatch) -> _VideoClock:
    import asyncio
    from types import SimpleNamespace

    clock = _VideoClock()
    monkeypatch.setattr(aiortc_adapter, "time", SimpleNamespace(monotonic=lambda: clock.now))
    # Replace the adapter's namespace only; do not change the pytest event loop clock.
    namespace = dict(vars(asyncio))
    namespace["sleep"] = clock.sleep
    monkeypatch.setattr(aiortc_adapter, "asyncio", SimpleNamespace(**namespace))
    return clock


async def _recv_at(session: WebRTCSession, ts: float):
    await session.video.put(VideoFrameData(np.zeros((4, 4, 3), dtype=np.uint8), 4, 4, ts))
    return await session.video.recv()


@pytest.mark.asyncio
async def test_buffered_source_reset_and_repeated_idle_stay_paced(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _patch_video_clock(monkeypatch)
    session = WebRTCSession(fps=25.0, mode="buffered")
    frames = [await _recv_at(session, ts) for ts in (100, 140, 180, 0, 0, 0)]
    assert [frame.pts for frame in frames] == [0, 40, 80, 120, 160, 200]
    assert clock.sleeps == pytest.approx([0.04] * 5)
    assert clock.now == pytest.approx(1000.2)


@pytest.mark.asyncio
async def test_buffered_fractional_source_intervals_do_not_accumulate_pts_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _patch_video_clock(monkeypatch)
    session = WebRTCSession(fps=25.0, mode="buffered")
    # FeatherTalk's 99 frames / 4s must occupy 4s, not 99 rounded 40ms intervals.
    frames = [await _recv_at(session, i * 4000.0 / 99) for i in range(199)]
    assert frames[99].pts == 4000
    assert frames[198].pts == 8000
    assert clock.now == pytest.approx(1008.0)
    assert all(right.pts > left.pts for left, right in zip(frames, frames[1:]))


@pytest.mark.asyncio
async def test_buffered_new_utterance_reanchors_pacing_but_preserves_pts(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _patch_video_clock(monkeypatch)
    session = WebRTCSession(fps=25.0, mode="buffered")
    frames = [await _recv_at(session, ts) for ts in (0, 40, 80, 120)]
    session.reset_clocks()
    clock.now += 2.0
    frames += [await _recv_at(session, ts) for ts in (0, 40, 80, 0, 0)]
    assert [frame.pts for frame in frames] == list(range(0, 360, 40))
    assert clock.sleeps == pytest.approx([0.04] * 7)


@pytest.mark.asyncio
async def test_buffered_variable_intervals_pace_the_frame_with_its_own_pts(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _patch_video_clock(monkeypatch)
    session = WebRTCSession(fps=25.0, mode="buffered")
    frames = [await _recv_at(session, ts) for ts in (0, 40, 120, 160)]
    assert [frame.pts for frame in frames] == [0, 40, 120, 160]
    assert clock.sleeps == pytest.approx([0.04, 0.08, 0.04])
