import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_TIMELINE_FPS, TIMELINE_FPS_OPTIONS, clipEnd, emptyHistory, frameTime, moveClip, replaceNarration, serializeTimeline, snapStart, sourceTime, splitClip,
  stretchClip, timelineReducer, trimClip, type NarrationClip, type TimelineClip,
} from "../src/lib/timelineEditing";

const clip: TimelineClip = {
  id: "clip", name: "presenter", kind: "video", url: "/video.mp4",
  sourceId: "action-id", origin: "livetalk_action",
  start: 5, duration: 4, track: 0, sourceStart: 2, sourceDuration: 12, playbackRate: 1,
};
const near = (actual: number, expected: number) => assert.ok(Math.abs(actual - expected) < 1e-7, `${actual} != ${expected}`);

test("moving clamps timeline position and track without changing source in/out", () => {
  const moved = moveClip(clip, -10, 1);
  assert.equal(moved.start, 0);
  assert.equal(moved.track, 1);
  assert.equal(moved.sourceStart, clip.sourceStart);
  assert.equal(moved.duration, clip.duration);
  assert.equal(moveClip({ ...clip, kind: "audio", track: 2 }, 1, 0).track, 2);
  assert.equal(moveClip(clip, 1, 2).track, 1);
});

test("left trimming preserves the timeline and source out points and can restore source", () => {
  const trimmed = trimClip(clip, "left", 1.5);
  near(trimmed.start, 6.5);
  near(trimmed.sourceStart, 3.5);
  near(trimmed.duration, 2.5);
  near(clipEnd(trimmed), clipEnd(clip));
  near(sourceTime(trimmed, clipEnd(trimmed)), sourceTime(clip, clipEnd(clip)));
  const restored = trimClip(clip, "left", -50);
  near(restored.sourceStart, 0);
  near(restored.start, 3);
  near(clipEnd(restored), 9);
  near(trimClip({ ...clip, start: 0.5 }, "left", -100).start, 0);
});

test("right trimming is bounded by the source and keeps at least one frame", () => {
  near(trimClip(clip, "right", 100).duration, 10);
  near(trimClip(clip, "right", -100).duration, 1 / DEFAULT_TIMELINE_FPS);
  const spedUp = { ...clip, playbackRate: 2 };
  near(trimClip(spedUp, "right", 100).duration, 5);
  const left = trimClip(spedUp, "left", 1);
  near(left.sourceStart, 4);
  near(left.duration, 3);
});

test("stretch changes playback speed while preserving the exact source interval", () => {
  for (const side of ["left", "right"] as const) {
    for (const delta of [-100, -1, 1, 100]) {
      const result = stretchClip(clip, side, delta);
      near(result.sourceStart, clip.sourceStart);
      near(result.duration * result.playbackRate, clip.duration * clip.playbackRate);
      assert.ok(result.start >= 0);
      assert.ok(result.playbackRate >= 0.1 - 1e-8 && result.playbackRate <= 8 + 1e-8);
      if (side === "left") near(clipEnd(result), clipEnd(clip));
      else near(result.start, clip.start);
    }
  }
  near(stretchClip(clip, "right", 4).playbackRate, 0.5);
});

test("splitting a trimmed, stretched clip keeps source playback continuous", () => {
  const stretched = stretchClip(clip, "right", 4);
  const parts = splitClip(stretched, 8, "right")!;
  assert.equal(parts[0].id, "clip");
  assert.equal(parts[1].id, "right");
  near(clipEnd(parts[0]), parts[1].start);
  near(sourceTime(parts[0], clipEnd(parts[0])), sourceTime(parts[1], parts[1].start));
  near(clipEnd(parts[1]), clipEnd(stretched));
  near(parts[0].duration + parts[1].duration, stretched.duration);
  assert.equal(splitClip(clip, clip.start, "bad"), null);
  assert.equal(splitClip(clip, clipEnd(clip), "bad"), null);
  assert.equal(splitClip(clip, 100, "bad"), null);
});

test("timeline JSON preserves track placement and the shared source of edited clips", () => {
  const edited = stretchClip(trimClip(clip, "left", 2), "right", 2);
  const [left, right] = splitClip(edited, 9, "right")!;
  const audio: NarrationClip = {
    ...clip, id: "narration-clip", sourceId: "audio-id", name: "配音 01", kind: "audio",
    url: "blob:voice", origin: "narration", narrationId: "line-1",
    track: 2, start: 0, duration: 3, sourceStart: 0, sourceDuration: 3,
    audioMetadata: { audio_id: "audio-id", voice_id: "voice-id", model_name: "indextts2_5", mime_type: "audio/wav" },
  };
  const timeline = serializeTimeline([left, moveClip(right, 12, 1), audio], {
    width: 720, height: 1280, aspectRatio: "9:16",
  });
  assert.ok(!timeline.includes("blob:"));
  assert.deepEqual(JSON.parse(timeline), {
    version: 1, resolution: { width: 720, height: 1280 }, aspect_ratio: "9:16",
    time_unit: "seconds", fps: 24, duration: 14,
    clips: [
      {
        id: "clip", kind: "video", track: 0, start: 7, duration: 2,
        source_start: 4, source_end: 5, playback_rate: 0.5,
        source: { id: "action-id", origin: "livetalk_action", name: "presenter", duration: 12 },
      },
      {
        id: "right", kind: "video", track: 1, start: 12, duration: 2,
        source_start: 5, source_end: 6, playback_rate: 0.5,
        source: { id: "action-id", origin: "livetalk_action", name: "presenter", duration: 12 },
      },
      {
        id: "narration-clip", kind: "audio", track: 2, start: 0, duration: 3,
        source_start: 0, source_end: 3, playback_rate: 1, narration_id: "line-1",
        source: {
          id: "audio-id", origin: "narration", name: "配音 01", duration: 3,
          audio_id: "audio-id", voice_id: "voice-id", model_name: "indextts2_5", mime_type: "audio/wav",
        },
      },
    ],
  });
});

test("each selectable frame rate controls editing and is included in the render timeline", () => {
  const time = 5.08;
  const output = { width: 720, height: 1280, aspectRatio: "9:16" };
  for (const fps of TIMELINE_FPS_OPTIONS) {
    const expected = 5 + Math.round(0.08 * fps) / fps;
    const moved = moveClip(clip, time, 0, fps);
    near(moved.start, expected);
    near(trimClip(clip, "right", -100, fps).duration, 1 / fps);
    near(splitClip(clip, time, "right", fps)![1].start, expected);
    assert.equal(JSON.parse(serializeTimeline([moved], { ...output, fps })).fps, fps);
  }
  const short = { ...clip, duration: 1 / 50 };
  assert.deepEqual(trimClip(short, "left", 10, 24), short);
});

test("snapping aligns starts and ends to playhead and neighbors only in the target track", () => {
  const other = { ...clip, id: "other", start: 12, duration: 3 };
  near(snapStart(clip, 11.95, [clip, other], 20, 0, 0.2), 12);
  near(snapStart(clip, 7.95, [clip, other], 20, 0, 0.2), 8);
  near(snapStart(clip, 11.9, [clip, other], 20, 1, 0.2), frameTime(11.9));
  near(snapStart(clip, 19.9, [clip], 20, 0, 0.2), 20);
});

test("switching avatars clears both video tracks and keeps audio edits through undo and redo", () => {
  const audio: TimelineClip = { ...clip, id: "audio", kind: "audio", track: 2, origin: "local_file" };
  const second = { ...clip, id: "second", track: 1 };
  const state = timelineReducer({
    past: [[], [audio], [audio, clip]],
    present: [audio, clip, second],
    future: [[audio, second], [{ ...audio, start: 8 }, second]],
  }, { type: "clearVideoTracks" });
  assert.deepEqual(state.present, [audio]);
  assert.deepEqual(timelineReducer(state, { type: "undo" }).present, []);
  assert.deepEqual(timelineReducer(state, { type: "redo" }).present, [{ ...audio, start: 8 }]);
});

test("a drag commits one history step; cancel/no-op preserves redo; new edits clear redo", () => {
  let state = timelineReducer(emptyHistory, { type: "edit", update: () => [clip] });
  const before = state.present;
  state = timelineReducer(state, { type: "preview", clips: [moveClip(clip, 7, 0)] });
  const after = [moveClip(clip, 8, 1)];
  state = timelineReducer(state, { type: "preview", clips: after });
  state = timelineReducer(state, { type: "commit", before, after });
  assert.equal(state.past.length, 2);
  state = timelineReducer(state, { type: "undo" });
  assert.deepEqual(state.present, [clip]);
  state = timelineReducer(state, { type: "commit", before: state.present, after: state.present });
  assert.equal(state.future.length, 1);
  state = timelineReducer(state, { type: "redo" });
  assert.deepEqual(state.present, after);
  state = timelineReducer(state, { type: "undo" });
  state = timelineReducer(state, { type: "edit", update: () => [] });
  assert.equal(state.future.length, 0);
});

test("generated narration follows card order and regenerating replaces the previous clip", () => {
  const imported: TimelineClip = { ...clip, id: "imported", kind: "audio", start: 0, track: 2, duration: 2 };
  const first: NarrationClip = { ...imported, id: "first", narrationId: "a", duration: 3 };
  const second: NarrationClip = { ...imported, id: "second", narrationId: "b", duration: 1 };
  const added = replaceNarration([clip, imported], [first, second]);
  assert.deepEqual(added.slice(2).map((item) => [item.id, item.start]), [["first", 2], ["second", 5]]);

  const reordered = replaceNarration(added, [second, first]);
  assert.deepEqual(reordered.slice(2).map((item) => [item.id, item.start]), [["second", 2], ["first", 3]]);
  const replaced = replaceNarration(reordered, [{ ...first, id: "fresh", url: "/fresh.wav", duration: 2 }]);
  assert.deepEqual(replaced.slice(0, 2), [clip, imported]);
  assert.deepEqual(replaced.filter((item) => item.narrationId === "a").map((item) => [item.id, item.start, item.url, item.duration]), [
    ["first", 3, "/fresh.wav", 2],
  ]);

  const expanded = replaceNarration(added, [{ ...first, duration: 4 }]);
  assert.equal(expanded.find((item) => item.narrationId === "b")?.start, 6);
  assert.deepEqual(expanded.slice(0, 2), [clip, imported]);
});
