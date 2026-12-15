import { Timeline, type TimelineState } from "@xzdarcy/react-timeline-editor";
import "@xzdarcy/react-timeline-editor/dist/react-timeline-editor.css";
import "./TimelineTracks.css";
import { memo, useEffect, useRef, useState, type KeyboardEvent, type ComponentProps, type ReactNode } from "react";
import {
  TIMELINE_FPS_OPTIONS, clipEnd, frameTime, newClipId, moveClip, splitClip, stretchClip, trimClip,
  type TimelineAction, type TimelineClip, type TimelineFps,
} from "../lib/timelineEditing";

type Props = {
  clips: TimelineClip[];
  fps: TimelineFps;
  onFpsChange: (fps: TimelineFps) => void;
  time: number;
  onSeek: (time: number) => void;
  onEditStart: () => void;
  dispatch: (action: TimelineAction) => void;
  posters: Record<string, string>;
  waveforms: Record<string, number[]>;
  showSecondVideo: boolean;
  locked: number[];
  onToggleLock: (track: number) => void;
  canUndo: boolean;
  canRedo: boolean;
  generationAction: ReactNode;
  controls: ReactNode;
  children: ReactNode;
};
const button = "timeline-button";
const trackNames = ["人物动作", "视频 2", "配音音频"];
const timelineRulerAndScrollbarHeight = 56;
const minTrackRowHeight = 44;

export function formatTimelineTime(value: number) {
  const seconds = Math.floor(value + 1e-6);
  const minutes = Math.floor(seconds / 60);
  return `${String(minutes).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}

const ClipArtwork = memo(function ClipArtwork({ clip, poster, peaks }: { clip: TimelineClip; poster?: string; peaks?: number[] }) {
  if (clip.kind === "video") return <div aria-hidden="true" className="timeline-filmstrip" style={poster ? { backgroundImage: `url("${poster}")` } : undefined} />;
  if (!peaks?.length) return null;
  return <canvas aria-hidden="true" className="timeline-waveform" width={384} height={32} ref={(canvas) => {
    const context = canvas?.getContext("2d");
    if (!context || !canvas) return;
    const start = clip.sourceStart / clip.sourceDuration;
    const span = clip.duration * clip.playbackRate / clip.sourceDuration;
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.fillStyle = "#047857";
    for (let x = 0; x < canvas.width; x += 2) {
      const index = Math.min(peaks.length - 1, Math.floor((start + x / canvas.width * span) * peaks.length));
      const height = Math.max(1, peaks[index] * canvas.height);
      context.fillRect(x, (canvas.height - height) / 2, 1, height);
    }
  }} />;
});

export function TimelineTracks({
  clips, fps, onFpsChange, time, onSeek, onEditStart, dispatch, posters, waveforms, showSecondVideo, locked, onToggleLock,
  canUndo, canRedo, generationAction, controls, children,
}: Props) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [viewportSize, setViewportSize] = useState({ width: 0, height: 0 });
  const viewport = useRef<HTMLDivElement>(null);
  const [snapping, setSnapping] = useState(true);
  const [edgeMode, setEdgeMode] = useState<"trim" | "stretch">("trim");
  const [dragging, setDragging] = useState(false);
  const dragRowHeight = useRef(minTrackRowHeight);
  const editor = useRef<TimelineState>(null);
  const resizeSide = useRef<"left" | "right" | null>(null);
  useEffect(() => { editor.current?.setTime(time); }, [time]);
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const observer = new ResizeObserver(([{ contentRect: { width, height } }]) => setViewportSize({ width, height }));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const selected = clips.find((clip) => clip.id === selectedId);
  const duration = Math.max(0, ...clips.map(clipEnd));
  const tracks = showSecondVideo || clips.some((clip) => clip.track === 1) ? [2, 0, 1] : [2, 0];
  const rowHeight = dragging
    ? dragRowHeight.current
    : Math.max(minTrackRowHeight, Math.floor((viewportSize.height - timelineRulerAndScrollbarHeight) / tracks.length));
  const editorHeight = Math.max(viewportSize.height, timelineRulerAndScrollbarHeight + rowHeight * tracks.length);
  const selectionLocked = Boolean(selected && locked.includes(selected.track));
  const frameDuration = 1 / fps;
  const cutTime = frameTime(time, fps);
  const splitTarget = selected ?? clips.find((clip) => !locked.includes(clip.track) && cutTime > clip.start && cutTime < clipEnd(clip));
  const canSplit = splitTarget && !locked.includes(splitTarget.track)
    && cutTime - splitTarget.start >= frameDuration - 1e-8 && clipEnd(splitTarget) - cutTime >= frameDuration - 1e-8;

  function seekToFrame(next: number) {
    onSeek(Math.max(0, Math.min(duration, frameTime(next, fps))));
  }

  function edit(update: (current: TimelineClip[]) => TimelineClip[]) {
    onEditStart();
    dispatch({ type: "edit", update });
  }
  function split() {
    if (!splitTarget || !canSplit) return;
    const parts = splitClip(splitTarget, cutTime, newClipId(), fps);
    if (!parts) return;
    edit((current) => current.flatMap((clip) => clip.id === splitTarget.id ? parts : [clip]));
    setSelectedId(parts[1].id);
  }
  function remove() {
    if (!selected || selectionLocked) return;
    edit((current) => current.filter((clip) => clip.id !== selected.id));
    setSelectedId(null);
  }
  function begin(side: "left" | "right" | null, id: string) {
    // Selecting a clip opens the inspector. Keep the row positions stable during the drag.
    dragRowHeight.current = rowHeight;
    onEditStart(); setSelectedId(id); setDragging(true); resizeSide.current = side;
  }
  function update(rows: ComponentProps<typeof Timeline>["editorData"]) {
    const locations = new Map(rows.flatMap(row => row.actions.map(action => [action.id, { action, track: Number(row.id) }] as const)));
    const side = resizeSide.current;
    dispatch({ type: "edit", update: current => current.map(clip => {
      const location = locations.get(clip.id);
      if (!location || locked.includes(clip.track)) return clip;
      const { action, track } = location;
      if (side) {
        const delta = side === "left" ? action.start - clip.start : action.end - clipEnd(clip);
        return edgeMode === "stretch" ? stretchClip(clip, side, delta, fps) : trimClip(clip, side, delta, fps);
      }
      const target = clip.kind === "audio" ? 2 : track === 2 ? clip.track : track;
      return locked.includes(target) ? clip : moveClip(clip, action.start, target, fps);
    }) });
    resizeSide.current = null; setDragging(false);
  }
  function history(type: "undo" | "redo") { onEditStart(); dispatch({ type }); }
  function keyDown(event: KeyboardEvent) {
    if ((event.target as HTMLElement).closest("input, select, textarea")) return;
    if (event.key === "Escape") { event.preventDefault(); return; }
    if (dragging) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") {
      event.preventDefault(); history(event.shiftKey ? "redo" : "undo");
    } else if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault(); remove();
    } else if (event.key.toLowerCase() === "s" && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault(); split();
    } else if (selected && !selectionLocked && ["ArrowLeft", "ArrowRight"].includes(event.key)) {
      event.preventDefault();
      const delta = (event.key === "ArrowLeft" ? -1 : 1) * (event.shiftKey ? 1 : frameDuration);
      const side = (event.target as HTMLElement).dataset.edge as "left" | "right" | undefined;
      const next = side ? (edgeMode === "stretch" ? stretchClip(selected, side, delta, fps) : trimClip(selected, side, delta, fps)) : moveClip(selected, selected.start + delta, selected.track, fps);
      edit((current) => current.map((clip) => clip.id === selected.id ? next : clip));
    }
  }

  const scale = 2;
  const visibleSeconds = Math.max(18, duration);
  const scaleWidth = Math.max(42, (viewportSize.width - 20) * scale / visibleSeconds * zoom);

  return <section className="timeline-studio-card timeline-track-panel" onKeyDown={keyDown} aria-label="时间线">
    <header className="timeline-track-header">
      <h2>时间线</h2>
      <div className="timeline-track-tools">
        <button type="button" className={button} aria-label="撤销" title="撤销" disabled={!canUndo || dragging} onClick={() => history("undo")}>↶</button>
        <button type="button" className={button} aria-label="重做" title="重做" disabled={!canRedo || dragging} onClick={() => history("redo")}>↷</button>
        <button type="button" className={button} disabled={!canSplit || dragging} title="在播放头切割 (S)" aria-label="在播放头切割" onClick={split}>✂</button>
        <button type="button" className={button} disabled={!selected || selectionLocked || dragging} onClick={remove}>删除</button>
        <button type="button" className={button} aria-pressed={snapping} onClick={() => setSnapping(!snapping)}>吸附</button>
        <label className="timeline-tool">边缘 <select aria-label="边缘操作" value={edgeMode} disabled={dragging} onChange={(event) => setEdgeMode(event.target.value as "trim" | "stretch")}><option value="trim">裁剪 / 恢复</option><option value="stretch">变速拉伸</option></select></label>
        {controls}
      </div>
      <div className="timeline-track-actions">
        <div className="timeline-zoom">
          <button type="button" className={button} aria-label="缩小时间线" disabled={dragging || zoom <= 0.5} onClick={() => setZoom((value) => Math.max(0.5, value - 0.25))}>−</button>
          <input aria-label="时间线缩放" type="range" min={0.5} max={3} step={0.05} value={zoom} disabled={dragging} onChange={(event) => setZoom(Number(event.target.value))} />
          <button type="button" className={button} aria-label="放大时间线" disabled={dragging || zoom >= 3} onClick={() => setZoom((value) => Math.min(3, value + 0.25))}>＋</button>
        </div>
        {generationAction}
      </div>
    </header>
    <div className="opentalking-timeline" tabIndex={0} aria-label="可编辑多轨时间线">
      <div className="timeline-track-labels">
        <div className="timeline-ruler-label">
          <select className={button} aria-label="时间线帧率" value={fps} disabled={dragging}
            onChange={(event) => onFpsChange(Number(event.target.value) as TimelineFps)}>
            {TIMELINE_FPS_OPTIONS.map((value) => <option key={value} value={value}>{value} fps</option>)}
          </select>
        </div>
        {tracks.map((track) => <div className="timeline-track-label" key={track} style={{ height: rowHeight }}>
          <span aria-hidden="true" className={track === 2 ? "text-emerald-700" : "text-cyan-700"}>{track === 2 ? "▥" : "▣"}</span>
          <span>{trackNames[track]}</span>
          <button type="button" className={button} aria-pressed={locked.includes(track)} title={locked.includes(track) ? "解锁轨道" : "锁定轨道"} aria-label={(locked.includes(track) ? "解锁" : "锁定") + trackNames[track]} disabled={dragging} onClick={() => onToggleLock(track)}>{locked.includes(track) ? "解锁" : "锁定"}</button>
        </div>)}
      </div>
      <div ref={viewport} className="min-w-0 flex-1">
        <Timeline ref={editor} style={{ width: "100%", height: editorHeight, minWidth: 0 }}
          editorData={tracks.map(track => ({ id: String(track), actions: clips.filter(clip => clip.track === track).map(clip => ({ id: clip.id, start: clip.start, end: clipEnd(clip), effectId: clip.kind, selected: clip.id === selectedId, movable: !locked.includes(track), flexible: !locked.includes(track) })) }))}
          effects={{ video: { id: "video", name: "视频" }, audio: { id: "audio", name: "音频" } }}
          rowHeight={rowHeight} scale={scale} scaleWidth={scaleWidth} scaleSplitCount={scale * fps}
          minScaleCount={Math.ceil((visibleSeconds + scale) / scale)} startLeft={10} gridSnap={snapping} dragLine={snapping} autoScroll
          onActionMoveStart={({ action }) => begin(null, action.id)}
          onActionResizeStart={({ action, dir }) => begin(dir, action.id)}
          onActionMoveEnd={() => setDragging(false)}
          onActionResizeEnd={() => setDragging(false)}
          onChange={update}
          onClickAction={(_, { action }) => setSelectedId(action.id)}
          onClickRow={(_, { time: next }) => seekToFrame(next)}
          onClickTimeArea={next => { seekToFrame(next); return false; }}
          onCursorDragStart={onEditStart}
          onCursorDrag={seekToFrame}
          getScaleRender={value => <span>{formatTimelineTime(value)}</span>}
          getActionRender={action => {
            const clip = clips.find(item => item.id === action.id);
            return clip ? <div className={`timeline-clip timeline-clip-${clip.kind}`} title={`${clip.name} · ${clip.duration.toFixed(2)}s · ${clip.playbackRate.toFixed(2)}×`}>
              <div className="timeline-clip-name">{clip.name}</div>
              <ClipArtwork clip={clip} poster={clip.posterUrl ?? posters[clip.url]} peaks={waveforms[clip.url]} />
            </div> : null;
          }}
        />
      </div>
    </div>
    {!clips.length && <p className="timeline-empty">生成或导入音频，再从动作素材添加视频片段。</p>}
    {selected && <div className="timeline-inspector">
      <span className="max-w-40 truncate font-semibold">{selected.name}</span>
      <label>开始(秒) <input aria-label="选中片段开始时间" type="number" disabled={selectionLocked} min={0} step={frameDuration} value={Number(selected.start.toFixed(3))} className="w-20 rounded border p-1" onChange={(event) => { const value = Number(event.target.value); if (Number.isFinite(value)) edit((current) => current.map((clip) => clip.id === selected.id ? moveClip(clip, value, clip.track, fps) : clip)); }} /></label>
      {selected.kind === "video" && <label>轨道 <select aria-label="选中片段轨道" value={selected.track} disabled={selectionLocked} onChange={event => { const track = Number(event.target.value); edit(current => current.map(clip => clip.id === selected.id ? { ...clip, track } : clip)); }} className="rounded border p-1"><option value={0} disabled={locked.includes(0)}>人物动作</option><option value={1} disabled={locked.includes(1)}>视频 2</option></select></label>}
      <span>源入点 {selected.sourceStart.toFixed(2)}s</span><span>时长 {selected.duration.toFixed(2)}s</span><span>速度 {selected.playbackRate.toFixed(2)}×</span>
    </div>}
    <div className="timeline-track-status">{children}</div>
  </section>;
}
