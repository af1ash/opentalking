import { clipEnd, type TimelineClip } from "./timelineEditing";

const SAMPLE_RATE = 16000;

function wavFile(samples: Float32Array): File {
  const bytesPerSample = 2;
  const data = new ArrayBuffer(44 + samples.length * bytesPerSample);
  const view = new DataView(data);
  const ascii = (offset: number, value: string) => {
    for (let index = 0; index < value.length; index++) view.setUint8(offset + index, value.charCodeAt(index));
  };

  ascii(0, "RIFF");
  view.setUint32(4, data.byteLength - 8, true);
  ascii(8, "WAVE");
  ascii(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, SAMPLE_RATE, true);
  view.setUint32(28, SAMPLE_RATE * bytesPerSample, true);
  view.setUint16(32, bytesPerSample, true);
  view.setUint16(34, bytesPerSample * 8, true);
  ascii(36, "data");
  view.setUint32(40, data.byteLength - 44, true);

  for (let index = 0; index < samples.length; index++) {
    const sample = Math.max(-1, Math.min(1, samples[index]));
    view.setInt16(44 + index * bytesPerSample, sample * (sample < 0 ? 32768 : 32767), true);
  }
  return new File([data], "timeline.wav", { type: "audio/wav" });
}

export async function renderTimelineAudio(clips: readonly TimelineClip[]): Promise<{ audioFile: File; message: string }> {
  const orderedClips = [...clips].sort((left, right) => left.start - right.start);
  const duration = Math.max(...clips.map(clipEnd));
  const context = new OfflineAudioContext(1, Math.ceil(duration * SAMPLE_RATE), SAMPLE_RATE);
  const buffers = new Map<string, AudioBuffer>();

  for (const clip of orderedClips) {
    let buffer = buffers.get(clip.url);
    if (!buffer) {
      try {
        const response = await fetch(clip.url);
        if (!response.ok) throw new Error("读取音频失败");
        buffer = await context.decodeAudioData(await response.arrayBuffer());
      } catch {
        throw new Error(`无法读取音频片段「${clip.name}」。`);
      }
      buffers.set(clip.url, buffer);
    }

    const source = context.createBufferSource();
    source.buffer = buffer;
    source.playbackRate.value = clip.playbackRate;
    source.connect(context.destination);
    source.start(clip.start, clip.sourceStart);
    source.stop(clipEnd(clip));
  }

  const rendered = await context.startRendering();
  const message = orderedClips.map((clip) => clip.narrationText).filter(Boolean).join("\n");
  return { audioFile: wavFile(rendered.getChannelData(0)), message };
}
