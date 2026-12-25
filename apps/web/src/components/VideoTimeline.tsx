import { forwardRef, useCallback, useEffect, useImperativeHandle, useReducer, useRef, useState, type ReactNode } from "react";
import { TimelineTracks, formatTimelineTime } from "./TimelineTracks";
import { MediaPoster } from "./MediaPoster";
import { PackedAlphaVideo } from "./PackedAlphaVideo";
import { clipEnd, emptyHistory, newClipId, replaceNarration, sourceTime, timelineReducer, type NarrationClip, type TimelineFps, type TimelineSource } from "../lib/timelineEditing";
import type { LiveTalkAudio } from "../lib/livetalk";
import type { EditableTimeline } from "../lib/offlineVideoProject";

export type NarrationAudio = LiveTalkAudio & { id: string; name: string; text: string };

export type TimelineEditor = {
  add: (source: TimelineSource) => void;
  addBlob: (blob: Blob, name: string, kind: TimelineSource["kind"]) => void;
  setNarration: (segments: NarrationAudio[]) => Promise<void>;
  getProjectTimeline: () => EditableTimeline;
  hasVideoActions: () => boolean;
  clearVideoTracks: () => void;
  removeNarration: (id: string) => void;
  pause: () => void;
};

type Props = {
  avatarId: string;
  fps: TimelineFps;
  onFpsChange: (fps: TimelineFps) => void;
  initialTimeline?: EditableTimeline;
  avatarPosterUrl?: string | null;
  audioPanel: ReactNode;
  assetPanel: ReactNode;
  generationAction: ReactNode;
  previewControls: ReactNode;
  previewClassName: string;
  backgroundColor?: string;
  backgroundUrl?: string;
  avatarLayer?: { leftPct: number; topPct: number; widthPct: number; heightPct: number };
};

async function readDuration(source: TimelineSource, signal: AbortSignal): Promise<number> {
  const duration = source.sourceDuration;
  if (duration != null && Number.isFinite(duration) && duration > 0) return duration;
  return new Promise((resolve, reject) => {
    const media = document.createElement(source.kind);
    const abort = () => finish("读取已取消");
    const timer = window.setTimeout(() => finish("读取素材时长超时"), 15000);
    function finish(error?: string) {
      const duration = media.duration;
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
      media.onloadedmetadata = media.onerror = null;
      media.removeAttribute("src");
      media.load();
      if (error) reject(new Error(error));
      else if (!Number.isFinite(duration) || duration <= 0) reject(new Error("素材时长无效"));
      else resolve(duration);
    }
    signal.addEventListener("abort", abort, { once: true });
    media.preload = "metadata";
    media.onloadedmetadata = () => finish();
    media.onerror = () => finish("浏览器无法读取此素材");
    media.src = source.url;
  });
}

const button = "timeline-button";
const STUDIO_PANELS = [
  ["preview", "视频预览"],
  ["audio", "音频生成"],
  ["assets", "视频素材"],
  ["tracks", "时间线"],
] as const;

async function readWaveform(blob: Blob) {
  const context = new AudioContext();
  try {
    const buffer = await context.decodeAudioData(await blob.arrayBuffer());
    const data = buffer.getChannelData(0);
    const count = Math.min(1024, data.length);
    return Array.from({ length: count }, (_, index) => {
      const start = Math.floor(index * data.length / count);
      const end = Math.floor((index + 1) * data.length / count);
      let peak = 0;
      for (let sample = start; sample < end; sample++) peak = Math.max(peak, Math.abs(data[sample]));
      return peak;
    });
  } finally {
    void context.close().catch(() => undefined);
  }
}

export const VideoTimeline = forwardRef<TimelineEditor, Props>(function VideoTimeline({
  avatarId, fps, onFpsChange, avatarPosterUrl, initialTimeline, previewClassName, backgroundColor, backgroundUrl, avatarLayer,
  audioPanel, assetPanel, generationAction, previewControls,
}, ref) {
  const [history, dispatch] = useReducer(timelineReducer, {
    ...emptyHistory, present: initialTimeline?.clips ?? [],
  });
  const clips = history.present;
  const duration = Math.max(0, ...clips.map(clipEnd));
  const frameDuration = 1 / fps;
  const [studioPanel, setStudioPanel] = useState<(typeof STUDIO_PANELS)[number][0]>("preview");
  const [track, setTrack] = useState(initialTimeline?.track ?? 0);
  const [locked, setLocked] = useState<number[]>(initialTimeline?.locked ?? []);
  const lockedTracks = useRef<number[]>(locked);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(0);
  const [imports, setImports] = useState<TimelineSource[]>(initialTimeline?.imports ?? []);
  const [volume, setVolume] = useState(1);
  const [waveforms, setWaveforms] = useState<Record<string, number[]>>({});
  const [posters, setPosters] = useState<Record<string, string>>({});
  const posterSources = useRef(new Set<string>());
  const canvas = useRef<HTMLDivElement>(null);
  const media = useRef(new Map<string, HTMLMediaElement>());
  const session = useRef<AbortController | null>(null);
  const videoLoads = useRef(new AbortController());
  const pendingVideos = useRef(0);
  const urls = useRef(new Set<string>());
  const queue = useRef(Promise.resolve());
  const clock = useRef({ time: 0, now: 0 });

  useEffect(() => {
    const controller = new AbortController();
    session.current = controller;
    videoLoads.current = new AbortController();
    return () => {
      controller.abort();
      videoLoads.current.abort();
      urls.current.forEach(url => URL.revokeObjectURL(url));
      urls.current.clear();
    };
  }, []);

  const append = useCallback((source: TimelineSource, imported = false) => {
    const sessionSignal = session.current?.signal;
    if (!sessionSignal || sessionSignal.aborted) return false;
    const isVideo = source.kind === "video";
    const signal = isVideo ? videoLoads.current.signal : sessionSignal;
    if (signal.aborted) return false;
    const lane = source.kind === "audio" ? 2 : track;
    if (locked.includes(lane)) {
      setError("目标轨道已锁定，请解锁后再添加素材。");
      return false;
    }
    if (isVideo) pendingVideos.current++;
    setPending(count => count + 1);
    setError("");
    // Resolve metadata in selection order so a short file cannot overtake an earlier action.
    queue.current = queue.current.then(async () => {
      try {
        if (signal.aborted) return;
        const length = await readDuration(source, signal);
        if (signal.aborted) return;
        const id = newClipId();
        setPlaying(false);
        dispatch({ type: "edit", update: current => [...current, {
          ...source, id, sourceId: source.id, duration: length, sourceDuration: length, sourceStart: 0, playbackRate: 1, track: lane,
          start: Math.max(0, ...current.filter(item => item.track === lane).map(clipEnd)),
        }] });
        if (imported) setImports(current => [...current, source]);
      } catch (reason) {
        if (signal.aborted) return;
        setError(source.name + "：" + (reason instanceof Error ? reason.message : "添加失败"));
        if (imported) {
          URL.revokeObjectURL(source.url);
          urls.current.delete(source.url);
        }
      } finally {
        if (signal.aborted && imported) {
          URL.revokeObjectURL(source.url);
          urls.current.delete(source.url);
        }
        if (!sessionSignal.aborted) {
          if (isVideo) pendingVideos.current--;
          setPending(count => count - 1);
        }
      }
    });
    return true;
  }, [locked, track]);

  const cacheWaveform = useCallback((blob: Blob, url: string, signal: AbortSignal) => {
    if (typeof AudioContext === "undefined") return;
    void readWaveform(blob).then((peaks) => {
      if (!signal.aborted && urls.current.has(url)) setWaveforms((current) => ({ ...current, [url]: peaks }));
    }).catch(() => { /* Some playable formats cannot be decoded by Web Audio. */ });
  }, []);

  useEffect(() => {
    const signal = session.current?.signal;
    if (!initialTimeline || !signal || typeof AudioContext === "undefined") return;
    const sources = new Set(initialTimeline.clips.filter((clip) => clip.kind === "audio").map((clip) => clip.url));
    for (const url of sources) {
      void fetch(url, { signal }).then(async (response) => {
        if (!response.ok) throw new Error("无法读取音频");
        const peaks = await readWaveform(await response.blob());
        if (!signal.aborted) setWaveforms((current) => ({ ...current, [url]: peaks }));
      }).catch(() => undefined);
    }
  }, [initialTimeline]);

  const addBlob = useCallback((blob: Blob, name: string, kind: TimelineSource["kind"]) => {
    const signal = session.current?.signal;
    if (!signal || signal.aborted) return;
    const url = URL.createObjectURL(blob);
    urls.current.add(url);
    if (!append({ id: newClipId(), url, name, kind, origin: "local_file" }, true)) {
      URL.revokeObjectURL(url);
      urls.current.delete(url);
      return;
    }
    if (kind === "audio") cacheWaveform(blob, url, signal);
  }, [append, cacheWaveform]);

  const setNarration = useCallback((segments: NarrationAudio[]) => {
    const work = queue.current.then(async () => {
      const signal = session.current?.signal;
      if (!signal || signal.aborted) return;
      if (lockedTracks.current.includes(2)) throw new Error("配音音轨已锁定，请先解锁。");
      const created: string[] = [];
      try {
        const narration: NarrationClip[] = [];
        for (const segment of segments) {
          const url = URL.createObjectURL(segment.blob);
          created.push(url);
          urls.current.add(url);
          const source: TimelineSource = {
            id: segment.audioMetadata.audio_id, kind: "audio", origin: "narration", name: segment.name,
            url, audioMetadata: segment.audioMetadata,
          };
          const length = await readDuration(source, signal);
          narration.push({
            ...source, id: newClipId(), sourceId: source.id, narrationId: segment.id, track: 2, start: 0, sourceStart: 0, sourceDuration: length,
            duration: length, playbackRate: 1, narrationText: segment.text,
          });
        }
        if (signal.aborted) throw new Error("时间线已关闭。");
        if (lockedTracks.current.includes(2)) throw new Error("配音音轨已锁定，请先解锁。");
        setPlaying(false);
        dispatch({ type: "edit", update: (current) => replaceNarration(current, narration) });
        for (const [index, clip] of narration.entries()) cacheWaveform(segments[index].blob, clip.url, signal);
      } catch (error) {
        for (const url of created) {
          URL.revokeObjectURL(url);
          urls.current.delete(url);
        }
        throw error;
      }
    });
    queue.current = work.catch(() => undefined);
    return work;
  }, [cacheWaveform]);

  useImperativeHandle(ref, () => ({
    add: append, addBlob, setNarration,
    getProjectTimeline: () => ({ clips, imports, track, locked }),
    hasVideoActions: () => pendingVideos.current > 0 || clips.some((clip) => clip.kind === "video"),
    clearVideoTracks: () => {
      videoLoads.current.abort();
      videoLoads.current = new AbortController();
      setPlaying(false);
      dispatch({ type: "clearVideoTracks" });
    },
    removeNarration: (id) => {
      if (lockedTracks.current.includes(2) && clips.some((clip) => clip.narrationId === id)) {
        throw new Error("配音音轨已锁定，请先解锁。");
      }
      setPlaying(false);
      dispatch({ type: "edit", update: (current) => current.filter((clip) => clip.narrationId !== id) });
    },
    pause: () => setPlaying(false),
  }), [append, addBlob, clips, imports, track, locked, setNarration]);

  function seek(next: number) {
    setPlaying(false);
    setTime(Math.min(duration, Math.max(0, next)));
  }

  useEffect(() => { setTime(previous => Math.min(duration, previous)); }, [duration]);
  useEffect(() => {
    if (!playing) return;
    let frame: number;
    function tick(now: number) {
      const next = clock.current.time + (now - clock.current.now) / 1000;
      setTime(Math.min(next, duration));
      if (next >= duration) setPlaying(false);
      else frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, duration]);

  const previewTime = duration > 0 && time >= duration ? Math.max(0, duration - frameDuration / 2) : time;
  useEffect(() => {
    for (const clip of clips) {
      const element = media.current.get(clip.id);
      if (!element) continue;
      const active = previewTime >= clip.start && previewTime < clipEnd(clip);
      if (!playing || !active) element.pause();
      if (!active) continue;
      if (playing && element.playbackRate !== clip.playbackRate) {
        try {
          element.playbackRate = clip.playbackRate;
        } catch {
          setError(`浏览器不支持以 ${clip.playbackRate.toFixed(2)} 倍速播放「${clip.name}」。请调整片段速度。`);
          setPlaying(false);
          return;
        }
      }
      const target = sourceTime(clip, previewTime);
      if ((!playing || !element.seeking) && Math.abs(element.currentTime - target) > (playing ? 0.12 : 0.001)) element.currentTime = target;
      if (playing && element.paused) {
        void element.play().catch((reason: Error) => {
          if (reason.name === "AbortError" || !element.isConnected) return;
          setError("无法播放素材：" + clip.name);
          setPlaying(false);
        });
      }
    }
  }, [clips, playing, previewTime]);

  const active = clips.filter(clip => clip.kind === "video" && previewTime >= clip.start && previewTime < clipEnd(clip))
    .sort((a, b) => a.track - b.track).at(-1);
  const layer = {
    left: `${avatarLayer?.leftPct ?? 0}%`, top: `${avatarLayer?.topPct ?? 0}%`,
    width: `${avatarLayer?.widthPct ?? 100}%`, height: `${avatarLayer?.heightPct ?? 100}%`,
  };

  function togglePlayback() {
    if (playing) { setPlaying(false); return; }
    if (!duration) return;
    const start = time >= duration ? 0 : time;
    clock.current = { time: start, now: performance.now() };
    setTime(start);
    setPlaying(true);
  }

  function stepToBoundary(direction: -1 | 1) {
    const points = [...new Set([0, duration, ...clips.flatMap((clip) => [clip.start, clipEnd(clip)])])].sort((a, b) => a - b);
    seek(direction < 0 ? [...points].reverse().find((point) => point < time - frameDuration / 2) ?? 0
      : points.find((point) => point > time + frameDuration / 2) ?? duration);
  }

  function capturePoster(video: HTMLVideoElement, url: string) {
    if (!video.videoWidth || posterSources.current.has(url)) return;
    posterSources.current.add(url);
    try {
      const image = document.createElement("canvas");
      image.width = 176;
      image.height = 99;
      image.getContext("2d")?.drawImage(video, 0, 0, image.width, image.height);
      const poster = image.toDataURL("image/jpeg", 0.74);
      setPosters((current) => ({ ...current, [url]: poster }));
    } catch { /* Playback stays available for cross-origin video. */ }
  }

  function fullscreen() {
    const target = canvas.current;
    if (target?.requestFullscreen) void target.requestFullscreen().catch(() => setError("当前浏览器无法全屏预览。"));
  }

  return <main className="timeline-studio" aria-label="离线视频制作" data-panel={studioPanel}>
    <div className="timeline-panel-switcher" role="group" aria-label="离线制作面板">
      {STUDIO_PANELS.map(([id, label]) => <button key={id} type="button" className={button}
        aria-pressed={studioPanel === id} onClick={() => setStudioPanel(id)}>{label}</button>)}
    </div>
    <div className="timeline-studio-grid">
      {audioPanel}
      <section className="timeline-studio-card timeline-preview-panel" aria-label="视频预览">
        <header className="timeline-card-heading flex-wrap">
          <h2><span className="timeline-heading-icon" aria-hidden="true">▣</span>视频预览</h2>
          <div className="ml-auto flex items-center gap-2">
            {previewControls}
            <button type="button" className={button} disabled={!duration} onClick={togglePlayback}>{playing ? "暂停预览" : "▶ 预览"}</button>
          </div>
        </header>
        <div ref={canvas} className="timeline-preview-stage">
          <div className={`timeline-preview-canvas relative overflow-hidden ${previewClassName}`} style={{ backgroundColor }}>
            {backgroundUrl && <img src={backgroundUrl} alt="" className="absolute inset-0 h-full w-full object-cover" />}
            {!active && (avatarId
              ? <div className="absolute" style={layer}><MediaPoster url={avatarPosterUrl} className="h-full w-full" /></div>
              : <div className="absolute inset-0 grid place-items-center text-sm text-slate-400">选择数字人形象后预览</div>)}
            {clips.map(clip => {
              if (clip.kind === "video" && clip.id !== active?.id) return null;
              const props = { src: clip.url, ref: (node: HTMLMediaElement | null) => {
                if (node) media.current.set(clip.id, node);
                else media.current.delete(clip.id);
              } };
              if (clip.kind === "audio") return <audio key={clip.id} {...props} preload="auto" ref={(node) => {
                if (node) node.volume = volume;
                props.ref(node);
              }} />;
              const Preview = clip.packedAlpha ? PackedAlphaVideo : "video";
              return <Preview key={clip.id} {...props} poster={clip.posterUrl}
                preload={playing || clip.origin === "local_file" || sourceTime(clip, previewTime) > 0.001 ? "auto" : "none"}
                muted playsInline onLoadedData={(event) => {
                  if (!clip.posterUrl && !clip.packedAlpha) capturePoster(event.currentTarget, clip.url);
                }}
                className="absolute object-contain" style={layer} />;
            })}
          </div>
        </div>
        <div className="timeline-transport">
          <input aria-label="播放位置" className="w-full" type="range" min={0} max={duration || 1} step={frameDuration} value={Math.min(time, duration)} disabled={!duration} onChange={event => seek(Number(event.target.value))} />
          <div className="timeline-transport-controls">
            <span className="text-xs tabular-nums text-slate-600">{formatTimelineTime(time)} / {formatTimelineTime(duration)}</span>
            <div className="flex items-center gap-1">
              <button type="button" className={button} aria-label="上一片段边界" title="上一片段边界" disabled={!duration} onClick={() => stepToBoundary(-1)}>◀▏</button>
              <button type="button" className="timeline-play" aria-label={playing ? "暂停时间线" : "播放时间线"} disabled={!duration} onClick={togglePlayback}>{playing ? "Ⅱ" : "▶"}</button>
              <button type="button" className={button} aria-label="下一片段边界" title="下一片段边界" disabled={!duration} onClick={() => stepToBoundary(1)}>▏▶</button>
            </div>
            <div className="flex items-center justify-end gap-1 sm:gap-2">
              <button type="button" className={button} aria-label={volume ? "静音" : "取消静音"} onClick={() => setVolume(volume ? 0 : 1)}>{volume ? "◖))" : "◖×"}</button>
              <input aria-label="预览音量" className="hidden w-14 sm:block" type="range" min={0} max={1} step={0.01} value={volume} onChange={(event) => setVolume(Number(event.target.value))} />
              <button type="button" className={button} aria-label="全屏预览" title="全屏预览" onClick={fullscreen}>⛶</button>
            </div>
          </div>
        </div>
      </section>
      {assetPanel}
    </div>
    <TimelineTracks clips={clips} fps={fps} onFpsChange={onFpsChange} time={time} onSeek={seek} onEditStart={() => setPlaying(false)} dispatch={dispatch}
      posters={posters} waveforms={waveforms} showSecondVideo={track === 1} locked={locked}
      canUndo={history.past.length > 0} canRedo={history.future.length > 0} generationAction={generationAction}
      onToggleLock={(lane) => {
        const current = lockedTracks.current;
        lockedTracks.current = current.includes(lane) ? current.filter((item) => item !== lane) : [...current, lane];
        setLocked(lockedTracks.current);
      }}
      controls={<>
        <label className="timeline-tool">添加到 <select aria-label="动作目标轨道" value={track} onChange={event => setTrack(Number(event.target.value))}><option value={0}>人物动作</option><option value={1}>视频 2</option></select></label>
        <label className={button}>导入音频<input type="file" accept="audio/*" className="sr-only" onChange={event => {
          const file = event.target.files?.[0];
          if (file) addBlob(file, file.name, "audio");
          event.target.value = "";
        }} /></label>
      </>}>
      {pending > 0 && <p role="status" className="text-xs text-slate-500">正在读取素材…</p>}
      {error && <p role="alert" className="text-xs text-red-600">{error}</p>}
      {imports.length > 0 && <details className="text-xs text-slate-600">
        <summary className="cursor-pointer font-semibold">已导入的素材</summary>
        <div className="mt-2 flex flex-wrap gap-2">
          {imports.map(source =>
            <button type="button" key={source.id} className={button} onClick={() => append(source)}>＋ {source.name}</button>)}
        </div>
      </details>}
    </TimelineTracks>
  </main>;
});
