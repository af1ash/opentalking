import assert from "node:assert/strict";
import test from "node:test";
import { renderTimelineAudio } from "../src/lib/timelineAudio";
import type { TimelineClip } from "../src/lib/timelineEditing";

test("renders a WAV and combines available narration text in timeline order", async (t) => {
  const decoded = {} as AudioBuffer;
  const scheduled: number[][] = [];
  const fetch = t.mock.method(globalThis, "fetch", async () => new Response("fake source audio"));
  const samples = new Float32Array(3 * 16000);
  samples[0] = -1;
  const original = Object.getOwnPropertyDescriptor(globalThis, "OfflineAudioContext");

  class TestOfflineAudioContext {
    constructor(channels: number, length: number, sampleRate: number) {
      assert.deepEqual([channels, length, sampleRate], [1, samples.length, 16000]);
    }

    destination = {};
    decodeAudioData = t.mock.fn(async () => decoded);

    createBufferSource() {
      const record: number[] = [];
      scheduled.push(record);
      return {
        buffer: null,
        playbackRate: { set value(rate: number) { record.push(rate); } },
        connect() {},
        start(when: number, offset: number) { record.push(when, offset); },
        stop(when: number) { record.push(when); },
      };
    }

    async startRendering() { return { getChannelData: () => samples }; }
  }

  Object.defineProperty(globalThis, "OfflineAudioContext", { value: TestOfflineAudioContext, configurable: true });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "OfflineAudioContext", original);
    else Reflect.deleteProperty(globalThis, "OfflineAudioContext");
  });

  const first: TimelineClip = {
    id: "first", url: "blob:voice", name: "配音 01", kind: "audio", track: 2,
    sourceId: "voice-source", origin: "narration",
    start: 0.5, duration: 1, sourceDuration: 4, sourceStart: 0.25, playbackRate: 1.5,
    narrationText: "第一段。",
  };
  const { audioFile: wav, message } = await renderTimelineAudio([
    { ...first, id: "second", start: 2, sourceStart: 2, playbackRate: 1, narrationText: "第二段。" },
    { ...first, id: "imported", start: 1.5, duration: 0.25, origin: "local_file", narrationText: undefined },
    first,
  ]);
  assert.equal(message, "第一段。\n第二段。");
  assert.equal(fetch.mock.callCount(), 1);
  assert.deepEqual(scheduled, [[1.5, 0.5, 0.25, 1.5], [1.5, 1.5, 0.25, 1.75], [1, 2, 2, 3]]);
  assert.equal(wav.type, "audio/wav");
  const data = await wav.arrayBuffer();
  const view = new DataView(data);
  assert.equal(new TextDecoder().decode(data.slice(0, 4)), "RIFF");
  assert.equal(view.getUint32(24, true), 16000);
  assert.equal(view.getUint32(40, true), samples.length * 2);
  assert.equal(view.getInt16(44, true), -32768);
});
