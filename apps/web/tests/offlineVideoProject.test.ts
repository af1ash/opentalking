import assert from "node:assert/strict";
import test from "node:test";
import type { ExportVideoItem } from "../src/lib/api";
import { createLiveTalkVideo } from "../src/lib/livetalk";
import { archiveProjectTimeline, restoreProjectTimeline, type OfflineVideoProject } from "../src/lib/offlineVideoProject";
import type { TimelineClip } from "../src/lib/timelineEditing";

test("submits the selected output format to the LiveTalk video endpoint", async (t) => {
  const project: OfflineVideoProject = {
    version: 1, title: "Sample", avatar: { id: "avatar", name: "Avatar", width: null, height: null },
    voiceId: "voice", model: "musetalk", output: { aspectRatio: "16:9", resolution: 1080, format: "mov" },
    composition: { backgroundId: null, backgroundColor: null, avatarAdjust: { x: 0, y: 0, scale: 1 }, anchor: "center", fit: "contain", baseScale: 1 },
    blocks: [], timeline: { clips: [], imports: [], track: 0, locked: [] },
  };
  const fetch = t.mock.method(globalThis, "fetch", async (url: string, options?: RequestInit) => {
    assert.match(url, /\/offline-video\/livetalk\/video$/);
    assert.ok(options?.body instanceof FormData);
    assert.equal(options.body.get("vformat"), "mov");
    return Response.json({ id: "export" });
  });

  await createLiveTalkVideo({
    avatarId: project.avatar.id, avatarName: project.avatar.name, title: project.title,
    model: project.model, videoFormat: "mov", audioFile: new File(["wav"], "audio.wav"),
    message: "Sample", voiceId: project.voiceId, timeline: "{}", project, projectMedia: [],
  });

  assert.equal(fetch.mock.callCount(), 1);
});

test("restores edited clips and their original media without persisting browser blob URLs", async () => {
  const url = URL.createObjectURL(new Blob(["audio"], { type: "audio/wav" }));
  try {
    const audio: TimelineClip = {
      id: "clip-1", sourceId: "audio-1", url, kind: "audio", origin: "narration", name: "配音",
      track: 2, start: 1, duration: 2, sourceStart: 0.5, sourceDuration: 4, playbackRate: 1.25,
      narrationId: "text-1", narrationText: "原始文案",
      audioMetadata: { audio_id: "audio-1", voice_id: "voice-1", model_name: "indextts2_5", mime_type: "audio/wav" },
    };
    const action: TimelineClip = {
      id: "clip-3", sourceId: "action-1", url: "https://old-host/actions/action-1", posterUrl: "https://old-host/poster",
      kind: "video", origin: "livetalk_action", name: "动作素材",
      track: 1, start: 0, duration: 3, sourceStart: 1, sourceDuration: 4, playbackRate: 1,
    };
    const { timeline, media } = await archiveProjectTimeline({
      clips: [audio, { ...audio, id: "clip-2", start: 5 }, action],
      imports: [], track: 1, locked: [0],
    });
    assert.deepEqual(media.map((file) => file.key), ["0"]);
    assert.equal(await media[0].blob.text(), "audio");
    assert.doesNotMatch(JSON.stringify(timeline), /blob:|old-host/);

    const restored = restoreProjectTimeline({
      video: { id: "export-1" } as ExportVideoItem,
      project: { timeline } as OfflineVideoProject,
    });
    assert.deepEqual(restored.clips[0], {
      ...audio, url: "http://127.0.0.1:5173/api/exports/videos/export-1/project/media/0",
    });
    assert.equal(restored.clips[1].url, restored.clips[0].url);
    assert.equal(restored.clips[1].start, 5);
    assert.match(restored.clips[2].url, /actions\/action-1\/media$/);
    assert.match(restored.clips[2].posterUrl ?? "", /actions\/action-1\/poster$/);
    assert.equal(restored.track, 1);
    assert.deepEqual(restored.locked, [0]);
  } finally {
    URL.revokeObjectURL(url);
  }
});
