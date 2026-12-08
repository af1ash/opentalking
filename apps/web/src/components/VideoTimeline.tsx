import { forwardRef, useCallback, useEffect, useImperativeHandle, useReducer, useRef, useState, type ReactNode } from "react";
import { buildApiUrl } from "../lib/api";
import { TimelineTracks } from "./TimelineTracks";
import { FRAME, clipEnd, emptyHistory, newClipId, sourceTime, timelineReducer, type TimelineSource } from "../lib/timelineEditing";

export type TimelineEditor = {
  add: (source: TimelineSource) => void;
  addBlob: (blob: Blob, name: string, kind: TimelineSource["kind"]) => void;
};

type Props = {
  avatarId: string;
  renderedVideo?: TimelineSource;
  compositionControls: ReactNode;
  outputSizeLabel: string;
  previewClassName: string;
  backgroundColor?: string;
  backgroundUrl?: string;
  avatarLayer?: { leftPct: number; topPct: number; widthPct: number; heightPct: number };
};

function readDuration(source: TimelineSource, signal: AbortSignal): Promise<number> {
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
      else if (!Number.isFinite(duration) || duration < FRAME) reject(new Error("素材时长无效"));
      else resolve(duration);
    }
    signal.addEventListener("abort", abort, { once: true });
    media.preload = "metadata";
    media.onloadedmetadata = () => finish();
    media.onerror = () => finish("浏览器无法读取此素材");
    media.src = source.url;
  });
}

const button = "rounded border border-slate-200 bg-white px-2 py-1 text-xs hover:border-cyan-500 disabled:opacity-40";

export const VideoTimeline = forwardRef<TimelineEditor, Props>(function VideoTimeline({
  avatarId, renderedVideo, previewClassName, backgroundColor, backgroundUrl, avatarLayer, compositionControls, outputSizeLabel,
}, ref) {
  const [history, dispatch] = useReducer(timelineReducer, emptyHistory);
  const clips = history.present;
  const duration = Math.max(0, ...clips.map(clipEnd));
  const [track, setTrack] = useState(0);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(0);
  const [imports, setImports] = useState<TimelineSource[]>([]);
  const media = useRef(new Map<string, HTMLMediaElement>());
  const session = useRef<AbortController | null>(null);
  const urls = useRef(new Set<string>());
  const queue = useRef(Promise.resolve());
  const clock = useRef({ time: 0, now: 0 });

  useEffect(() => {
    const controller = new AbortController();
    session.current = controller;
    return () => {
      controller.abort();
      urls.current.forEach(url => URL.revokeObjectURL(url));
      urls.current.clear();
    };
  }, []);

  const append = useCallback((source: TimelineSource, imported = false) => {
    const signal = session.current?.signal;
    if (!signal || signal.aborted) return;
    const lane = source.kind === "audio" ? 2 : track;
    setPending(count => count + 1);
    setError("");
    // Resolve metadata in selection order so a short file cannot overtake an earlier action.
    queue.current = queue.current.then(async () => {
      if (signal.aborted) return;
      try {
        const length = await readDuration(source, signal);
        if (signal.aborted) return;
        const id = newClipId();
        setPlaying(false);
        dispatch({ type: "edit", update: current => [...current, {
          ...source, id, duration: length, sourceDuration: length, sourceStart: 0, playbackRate: 1, track: lane,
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
        if (!signal.aborted) setPending(count => count - 1);
      }
    });
  }, [track]);

  const addBlob = useCallback((blob: Blob, name: string, kind: TimelineSource["kind"]) => {
    if (!session.current || session.current.signal.aborted) return;
    const url = URL.createObjectURL(blob);
    urls.current.add(url);
    append({ id: newClipId(), url, name, kind }, true);
  }, [append]);
  useImperativeHandle(ref, () => ({ add: append, addBlob }), [append, addBlob]);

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

  useEffect(() => {
    for (const clip of clips) {
      const element = media.current.get(clip.id);
      if (!element) continue;
      const active = time >= clip.start && time < clipEnd(clip);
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
      const target = sourceTime(clip, time);
      if ((!playing || !element.seeking) && Math.abs(element.currentTime - target) > (playing ? 0.12 : 0.001)) element.currentTime = target;
      if (playing && element.paused) {
        void element.play().catch((reason: Error) => {
          if (reason.name === "AbortError" || !element.isConnected) return;
          setError("无法播放素材：" + clip.name);
          setPlaying(false);
        });
      }
    }
  }, [clips, playing, time]);

  const active = clips.filter(clip => clip.kind === "video" && time >= clip.start && time < clipEnd(clip))
    .sort((a, b) => a.track - b.track).at(-1);
  const layer = {
    left: `${avatarLayer?.leftPct ?? 0}%`, top: `${avatarLayer?.topPct ?? 0}%`,
    width: `${avatarLayer?.widthPct ?? 100}%`, height: `${avatarLayer?.heightPct ?? 100}%`,
  };

  return <section aria-label="画面与时间线编辑" className="mt-4 space-y-3">
    <div className="flex items-center justify-between gap-2"><h3 className="text-sm font-semibold">画布预览</h3><span className="text-xs text-slate-500">{outputSizeLabel}</span></div>
    <div className={`relative mx-auto overflow-hidden rounded bg-slate-950 ${previewClassName}`} style={{ backgroundColor }}>
      {backgroundUrl && <img src={backgroundUrl} alt="背景" className="absolute inset-0 h-full w-full object-cover" />}
      {!active && avatarId && <img src={buildApiUrl(`/avatars/${encodeURIComponent(avatarId)}/preview`)} alt="形象预览" className="absolute object-contain" style={layer} />}
      {clips.map(clip => {
        const props = { src: clip.url, preload: "auto", ref: (node: HTMLMediaElement | null) => {
          if (node) media.current.set(clip.id, node);
          else media.current.delete(clip.id);
        } };
        return clip.kind === "audio" ? <audio key={clip.id} {...props} /> :
          <video key={clip.id} {...props} muted playsInline hidden={clip.id !== active?.id} className="absolute object-contain" style={layer} />;
      })}
    </div>
    <div className="flex flex-wrap items-center gap-2">
      <button type="button" className={button} disabled={!clips.length} onClick={() => {
        if (playing) { setPlaying(false); return; }
        const start = time >= duration ? 0 : time;
        clock.current = { time: start, now: performance.now() };
        setTime(start);
        setPlaying(true);
      }}>{playing ? "暂停" : "播放时间线"}</button>
      <button type="button" className={button} onClick={() => seek(0)}>回到起点</button>
      <span className="text-xs tabular-nums">{time.toFixed(2)} / {duration.toFixed(2)} 秒</span>
    </div>
    <input aria-label="播放位置" className="w-full" type="range" min={0} max={duration || 1} step="0.01" value={Math.min(time, duration)} onChange={event => seek(Number(event.target.value))} />
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <label>动作目标轨道 <select value={track} onChange={event => setTrack(Number(event.target.value))}><option value={0}>视频 1</option><option value={1}>视频 2</option></select></label>
      <label className={button}>导入音频<input type="file" accept="audio/*" className="sr-only" onChange={event => {
        const file = event.target.files?.[0];
        if (file) addBlob(file, file.name, "audio");
        event.target.value = "";
      }} /></label>
      {(renderedVideo ? [...imports, renderedVideo] : imports).map(source =>
        <button type="button" key={source.id} className={button} onClick={() => append(source)}>＋ {source.name}</button>)}
    </div>
    {pending > 0 && <p role="status" className="text-xs">正在读取素材…</p>}
    {error && <p role="alert" className="text-xs text-red-600">{error}</p>}
    <TimelineTracks clips={clips} time={time} onSeek={seek} onEditStart={() => setPlaying(false)} dispatch={dispatch} canUndo={history.past.length > 0} canRedo={history.future.length > 0} />
    {!clips.length && <p className="text-xs text-slate-500">从形象素材库添加动作，或生成口播音频开始编排。</p>}
    <details className="rounded-lg border p-3"><summary className="cursor-pointer text-sm font-semibold">画面构图</summary>{compositionControls}</details>
  </section>;
});
