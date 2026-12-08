import { Timeline, type TimelineState } from "@xzdarcy/react-timeline-editor";
import "@xzdarcy/react-timeline-editor/dist/react-timeline-editor.css";
import "./TimelineTracks.css";
import { useEffect, useRef, useState, type KeyboardEvent, type ComponentProps } from "react";
import {
  FRAME, clipEnd, frameTime, newClipId, moveClip, splitClip, stretchClip, trimClip,
  type TimelineAction, type TimelineClip,
} from "../lib/timelineEditing";

type Props = {
  clips: TimelineClip[];
  time: number;
  onSeek: (time: number) => void;
  onEditStart: () => void;
  dispatch: (action: TimelineAction) => void;
  canUndo: boolean;
  canRedo: boolean;
};
const button = "rounded border border-slate-200 bg-white px-2 py-1 text-xs hover:border-cyan-500 disabled:opacity-40";

export function TimelineTracks({ clips, time, onSeek, onEditStart, dispatch, canUndo, canRedo }: Props) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [pixelsPerSecond, setPixelsPerSecond] = useState(32);
  const [snapping, setSnapping] = useState(true);
  const [edgeMode, setEdgeMode] = useState<"trim" | "stretch">("trim");
  const [dragging, setDragging] = useState(false);
  const editor = useRef<TimelineState>(null);
  const resizeSide = useRef<"left" | "right" | null>(null);
  useEffect(() => { editor.current?.setTime(time); }, [time]);
  const selected = clips.find((clip) => clip.id === selectedId);
  const duration = Math.max(0, ...clips.map(clipEnd));
  const splitTarget = selected ?? clips.find((clip) => time > clip.start && time < clipEnd(clip));
  const canSplit = splitTarget && time - splitTarget.start >= FRAME - 1e-8 && clipEnd(splitTarget) - time >= FRAME - 1e-8;

  function edit(update: (current: TimelineClip[]) => TimelineClip[]) {
    onEditStart();
    dispatch({ type: "edit", update });
  }
  function split() {
    if (!splitTarget) return;
    const parts = splitClip(splitTarget, time, newClipId());
    if (!parts) return;
    edit((current) => current.flatMap((clip) => clip.id === splitTarget.id ? parts : [clip]));
    setSelectedId(parts[1].id);
  }
  function remove() {
    if (!selected) return;
    edit((current) => current.filter((clip) => clip.id !== selected.id));
    setSelectedId(null);
  }
  function begin(side: "left" | "right" | null, id: string) {
    onEditStart(); setSelectedId(id); setDragging(true); resizeSide.current = side;
  }
  function update(rows: ComponentProps<typeof Timeline>["editorData"]) {
    const locations = new Map(rows.flatMap(row => row.actions.map(action => [action.id, { action, track: Number(row.id) }] as const)));
    const side = resizeSide.current;
    dispatch({ type: "edit", update: current => current.map(clip => {
      const location = locations.get(clip.id);
      if (!location) return clip;
      const { action, track } = location;
      if (side) {
        const delta = side === "left" ? action.start - clip.start : action.end - clipEnd(clip);
        return edgeMode === "stretch" ? stretchClip(clip, side, delta) : trimClip(clip, side, delta);
      }
      return moveClip(clip, action.start, clip.kind === "audio" ? 2 : track === 2 ? clip.track : track);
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
    } else if (selected && ["ArrowLeft", "ArrowRight"].includes(event.key)) {
      event.preventDefault();
      const delta = (event.key === "ArrowLeft" ? -1 : 1) * (event.shiftKey ? 1 : FRAME);
      const side = (event.target as HTMLElement).dataset.edge as "left" | "right" | undefined;
      const next = side ? (edgeMode === "stretch" ? stretchClip(selected, side, delta) : trimClip(selected, side, delta)) : moveClip(selected, selected.start + delta, selected.track);
      edit((current) => current.map((clip) => clip.id === selected.id ? next : clip));
    }
  }

  return <div className="space-y-3" onKeyDown={keyDown}>
    <div className="flex flex-wrap items-center gap-2">
      <button type="button" className={button} disabled={!canUndo || dragging} onClick={() => history("undo")}>撤销</button>
      <button type="button" className={button} disabled={!canRedo || dragging} onClick={() => history("redo")}>重做</button>
      <button type="button" className={button} disabled={!canSplit || dragging} onClick={split}>在播放头切割 (S)</button>
      <button type="button" className={button} disabled={!selected || dragging} onClick={remove}>删除片段</button>
      <label className="text-xs">边缘操作 <select aria-label="边缘操作" value={edgeMode} disabled={dragging} onChange={(event) => setEdgeMode(event.target.value as "trim" | "stretch")} className="rounded border p-1"><option value="trim">裁剪 / 恢复素材</option><option value="stretch">变速拉伸</option></select></label>
      <label className="flex items-center gap-1 text-xs"><input type="checkbox" checked={snapping} onChange={(event) => setSnapping(event.target.checked)} />吸附</label>
      <label className="flex items-center gap-1 text-xs">缩放<input aria-label="时间线缩放" type="range" min={8} max={160} step={4} value={pixelsPerSecond} disabled={dragging} onChange={(event) => setPixelsPerSecond(Number(event.target.value))} className="w-24" /></label>
    </div>
    <p className="text-xs text-slate-500">拖动片段移动，拖动两端裁剪或变速拉伸；点击标尺或拖动播放头定位。选择片段后可切割、删除或使用方向键微调。</p>
    <div className="opentalking-timeline flex min-w-0 overflow-hidden rounded-lg border border-slate-200" tabIndex={0} aria-label="可编辑多轨时间线">
      <div className="shrink-0 bg-slate-100 text-xs font-semibold text-slate-600" style={{ width: 72 }}>
        <div className="h-[42px] px-2 pt-2 text-[10px]">30 fps</div>
        {["视频 1", "视频 2", "音频"].map(label => <div key={label} className="flex h-16 items-center border-t border-slate-200 px-2">{label}</div>)}
      </div>
      <Timeline ref={editor} style={{ width: "100%", height: 250, minWidth: 0 }}
        editorData={[0, 1, 2].map(track => ({ id: String(track), actions: clips.filter(clip => clip.track === track).map(clip => ({ id: clip.id, start: clip.start, end: clipEnd(clip), effectId: clip.kind, selected: clip.id === selectedId })) }))}
        effects={{ video: { id: "video", name: "视频" }, audio: { id: "audio", name: "音频" } }}
        rowHeight={64} scale={1} scaleWidth={pixelsPerSecond} scaleSplitCount={30}
        minScaleCount={Math.ceil(Math.max(30, duration + 10))} startLeft={0} gridSnap={snapping} dragLine={snapping} autoScroll
        onActionMoveStart={({ action }) => begin(null, action.id)}
        onActionResizeStart={({ action, dir }) => begin(dir, action.id)}
        onActionMoveEnd={() => setDragging(false)}
        onActionResizeEnd={() => setDragging(false)}
        onChange={update}
        onClickAction={(_, { action }) => setSelectedId(action.id)}
        onClickRow={(_, { time: next }) => onSeek(Math.max(0, Math.min(duration, frameTime(next))))}
        onClickTimeArea={next => { onSeek(Math.max(0, Math.min(duration, frameTime(next)))); return false; }}
        onCursorDragStart={onEditStart}
        onCursorDrag={next => onSeek(Math.max(0, Math.min(duration, frameTime(next))))}
        getScaleRender={value => <span>{value}s</span>}
        getActionRender={action => {
          const clip = clips.find(item => item.id === action.id);
          return clip ? <div className={`h-full overflow-hidden rounded px-3 py-2 text-xs text-white ${clip.kind === "audio" ? "bg-emerald-600" : "bg-cyan-700"}`} title={clip.name}><div className="truncate">{clip.name}</div><span className="text-[10px] opacity-80">{clip.duration.toFixed(2)}s · {clip.playbackRate.toFixed(2)}×</span></div> : null;
        }}
      />
    </div>
    {selected && <div className="flex flex-wrap items-center gap-3 rounded border border-slate-200 bg-slate-50 p-3 text-xs">
      <span className="max-w-40 truncate font-semibold">{selected.name}</span>
      <label>开始(秒) <input aria-label="选中片段开始时间" type="number" min={0} step={FRAME} value={Number(selected.start.toFixed(3))} className="w-20 rounded border p-1" onChange={(event) => { const value = Number(event.target.value); if (Number.isFinite(value)) edit((current) => current.map((clip) => clip.id === selected.id ? moveClip(clip, value, clip.track) : clip)); }} /></label>
      {selected.kind === "video" && <label>轨道 <select aria-label="选中片段轨道" value={selected.track} onChange={event => { const track = Number(event.target.value); edit(current => current.map(clip => clip.id === selected.id ? moveClip(clip, clip.start, track) : clip)); }} className="rounded border p-1"><option value={0}>视频 1</option><option value={1}>视频 2</option></select></label>}
      <span>源入点 {selected.sourceStart.toFixed(2)}s</span><span>时长 {selected.duration.toFixed(2)}s</span><span>速度 {selected.playbackRate.toFixed(2)}×</span>
    </div>}
  </div>;
}
