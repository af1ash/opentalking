// Timeline/source coordinate model adapted from omniclip's effect-trim.ts and
// effect-manager.ts. See third_party/omniclip.LICENSE for the upstream license.
export type NarrationSourceMetadata = {
  audio_id: string;
  voice_id: string;
  model_name: string;
  mime_type: string;
  duration_factor?: number;
  emo_alpha?: number;
  emo_prompt_id?: string;
};

export type TimelineSource = {
  id: string;
  name: string;
  url: string;
  kind: "video" | "audio";
  origin: "livetalk_action" | "opentalking_export" | "local_file" | "narration";
  audioMetadata?: NarrationSourceMetadata;
  posterUrl?: string;
  packedAlpha?: boolean;
  sourceDuration?: number | null;
};
export type TimelineClip = TimelineSource & {
  sourceId: string;
  start: number;
  duration: number;
  track: number;
  sourceStart: number;
  sourceDuration: number;
  playbackRate: number;
  narrationId?: string;
  narrationText?: string;
};
let clipSerial = 0;
const clipIdPrefix = Math.random().toString(36).slice(2);
export function newClipId(): string {
  return `timeline-${clipIdPrefix}-${++clipSerial}`;
}

export const TIMELINE_FPS = 30;
export const FRAME = 1 / TIMELINE_FPS;
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value));
export const frameTime = (value: number) => Math.round(value * TIMELINE_FPS) / TIMELINE_FPS;
export const clipEnd = (clip: TimelineClip) => clip.start + clip.duration;
export const sourceTime = (clip: TimelineClip, timelineTime: number) =>
  clip.sourceStart + clamp(timelineTime - clip.start, 0, clip.duration) * clip.playbackRate;

export function serializeTimeline(
  clips: readonly TimelineClip[],
  { width, height, aspectRatio }: { width: number; height: number; aspectRatio: string },
): string {
  return JSON.stringify({
    version: 1,
    resolution: { width, height },
    aspect_ratio: aspectRatio,
    time_unit: "seconds",
    fps: TIMELINE_FPS,
    duration: clips.reduce((end, clip) => Math.max(end, clipEnd(clip)), 0),
    clips: clips.map((clip) => ({
      id: clip.id,
      kind: clip.kind,
      track: clip.track,
      start: clip.start,
      duration: clip.duration,
      source_start: clip.sourceStart,
      source_end: clip.sourceStart + clip.duration * clip.playbackRate,
      playback_rate: clip.playbackRate,
      narration_id: clip.narrationId,
      source: {
        id: clip.sourceId,
        origin: clip.origin,
        name: clip.name,
        duration: clip.sourceDuration,
        ...clip.audioMetadata,
      },
    })),
  });
}

export function moveClip(clip: TimelineClip, start: number, track: number): TimelineClip {
  return { ...clip, start: Math.max(0, frameTime(start)), track: clip.kind === "audio" ? 2 : clamp(Math.round(track), 0, 1) };
}

// Dragging an edge reveals/trims the source; the opposite timeline edge stays fixed.
export function trimClip(clip: TimelineClip, side: "left" | "right", delta: number): TimelineClip {
  const offset = frameTime(delta);
  if (side === "left") {
    const change = clamp(offset, Math.max(-clip.start, -clip.sourceStart / clip.playbackRate), clip.duration - FRAME);
    return { ...clip, start: clip.start + change, sourceStart: Math.max(0, clip.sourceStart + change * clip.playbackRate), duration: clip.duration - change };
  }
  const available = (clip.sourceDuration - clip.sourceStart) / clip.playbackRate;
  return { ...clip, duration: clamp(clip.duration + offset, FRAME, available) };
}

// Stretch keeps both source in/out points, changing speed instead of inventing frames.
export function stretchClip(clip: TimelineClip, side: "left" | "right", delta: number): TimelineClip {
  const sourceLength = clip.duration * clip.playbackRate;
  const desired = clip.duration + frameTime(delta) * (side === "left" ? -1 : 1);
  const maxDuration = Math.min(sourceLength / 0.1, side === "left" ? clipEnd(clip) : Infinity);
  const duration = clamp(desired, Math.max(FRAME, sourceLength / 8), maxDuration);
  return { ...clip, start: side === "left" ? clipEnd(clip) - duration : clip.start, duration, playbackRate: sourceLength / duration };
}

export function splitClip(clip: TimelineClip, time: number, rightId: string): [TimelineClip, TimelineClip] | null {
  const cut = frameTime(time);
  const leftDuration = cut - clip.start;
  if (leftDuration < FRAME - 1e-8 || clip.duration - leftDuration < FRAME - 1e-8) return null;
  return [
    { ...clip, duration: leftDuration },
    { ...clip, id: rightId, start: cut, sourceStart: clip.sourceStart + leftDuration * clip.playbackRate, duration: clip.duration - leftDuration },
  ];
}

export type NarrationClip = TimelineClip & { narrationId: string };

export function replaceNarration(clips: TimelineClip[], narration: NarrationClip[]): TimelineClip[] {
  const ids = new Set(narration.map((clip) => clip.narrationId));
  const existing = clips.filter((clip) => clip.narrationId && ids.has(clip.narrationId))
    .sort((left, right) => left.start - right.start);
  let start = existing.length
    ? existing[0].start
    : Math.max(0, ...clips.filter((clip) => clip.kind === "audio").map(clipEnd));

  const generated = narration.map((clip) => {
    const previous = existing.find((item) => item.narrationId === clip.narrationId);
    const placed = { ...clip, id: previous?.id ?? clip.id, start };
    start = clipEnd(placed);
    return placed;
  });

  const untouched = clips.filter((clip) => !clip.narrationId || !ids.has(clip.narrationId));
  if (!existing.length) return [...untouched, ...generated];

  // Keep consecutive narration contiguous when the replacement has a different duration.
  let boundary = Math.max(...existing.map(clipEnd));
  const offset = start - boundary;
  const shifted = new Map<string, TimelineClip>();
  const following = untouched.filter((clip) => clip.narrationId && clip.start >= boundary - 1e-8)
    .sort((left, right) => left.start - right.start);
  for (const clip of following) {
    if (Math.abs(clip.start - boundary) >= 1e-8) break;
    shifted.set(clip.id, { ...clip, start: clip.start + offset });
    boundary = clipEnd(clip);
  }

  return [...untouched.map((clip) => shifted.get(clip.id) ?? clip), ...generated];
}

export function snapStart(clip: TimelineClip, start: number, clips: TimelineClip[], playhead: number, track: number, threshold: number): number {
  const targets = [0, playhead, ...clips.filter((item) => item.id !== clip.id && item.track === track).flatMap((item) => [item.start, clipEnd(item)])];
  let result = Math.max(0, frameTime(start));
  let distance = threshold;
  for (const target of targets) {
    for (const candidate of [target, target - clip.duration]) {
      const difference = Math.abs(candidate - start);
      if (candidate >= 0 && difference < distance) { result = candidate; distance = difference; }
    }
  }
  return Math.max(0, frameTime(result));
}

export type TimelineHistory = { past: TimelineClip[][]; present: TimelineClip[]; future: TimelineClip[][] };
export type TimelineAction =
  | { type: "edit"; update: (clips: TimelineClip[]) => TimelineClip[] }
  | { type: "preview"; clips: TimelineClip[] }
  | { type: "commit"; before: TimelineClip[]; after: TimelineClip[] }
  | { type: "undo" }
  | { type: "redo" };
export const emptyHistory: TimelineHistory = { past: [], present: [], future: [] };
export function timelineReducer(state: TimelineHistory, action: TimelineAction): TimelineHistory {
  if (action.type === "preview") return { ...state, present: action.clips };
  if (action.type === "undo") {
    const previous = state.past.at(-1);
    return previous ? { past: state.past.slice(0, -1), present: previous, future: [state.present, ...state.future] } : state;
  }
  if (action.type === "redo") {
    const next = state.future[0];
    return next ? { past: [...state.past, state.present], present: next, future: state.future.slice(1) } : state;
  }
  const before = action.type === "commit" ? action.before : state.present;
  const after = action.type === "commit" ? action.after : action.update(state.present);
  if (JSON.stringify(before) === JSON.stringify(after)) return { ...state, present: after };
  return { past: [...state.past.slice(-49), before], present: after, future: [] };
}
