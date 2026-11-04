import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import {
  FRAME, clipEnd, frameTime, moveClip, snapStart, splitClip, stretchClip, trimClip,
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
type Gesture = {
  pointerId: number;
  mode: "move" | "left" | "right" | "seek";
  clip?: TimelineClip;
  before: TimelineClip[];
  after: TimelineClip[];
  x: number;
  scroll: number;
};
const LABEL_WIDTH = 80;
const button = "rounded border border-slate-200 bg-white px-2 py-1 text-xs hover:border-cyan-500 disabled:opacity-40";

export function TimelineTracks({ clips, time, onSeek, onEditStart, dispatch, canUndo, canRedo }: Props) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [pixelsPerSecond, setPixelsPerSecond] = useState(32);
  const [snapping, setSnapping] = useState(true);
  const [edgeMode, setEdgeMode] = useState<"trim" | "stretch">("trim");
  const [dragging, setDragging] = useState(false);
  const viewport = useRef<HTMLDivElement>(null);
  const lanes = useRef(new Map<number, HTMLDivElement>());
  const gesture = useRef<Gesture | null>(null);
  const selected = clips.find((clip) => clip.id === selectedId);
  const duration = Math.max(0, ...clips.map(clipEnd));
  const visibleDuration = Math.max(30, duration + 10);
  const width = visibleDuration * pixelsPerSecond;
  const tickStep = pixelsPerSecond < 16 ? 5 : pixelsPerSecond < 48 ? 2 : 1;
  const splitTarget = selected ?? clips.find((clip) => time > clip.start && time < clipEnd(clip));
  const canSplit = splitTarget && time - splitTarget.start >= FRAME - 1e-8 && clipEnd(splitTarget) - time >= FRAME - 1e-8;

  function edit(update: (current: TimelineClip[]) => TimelineClip[]) {
    onEditStart();
    dispatch({ type: "edit", update });
  }
  function split() {
    if (!splitTarget) return;
    const parts = splitClip(splitTarget, time, crypto.randomUUID());
    if (!parts) return;
    edit((current) => current.flatMap((clip) => clip.id === splitTarget.id ? parts : [clip]));
    setSelectedId(parts[1].id);
  }
  function remove() {
    if (!selected) return;
    edit((current) => current.filter((clip) => clip.id !== selected.id));
    setSelectedId(null);
  }
  function seek(clientX: number) {
    const node = viewport.current;
    if (node) onSeek(Math.max(0, Math.min(duration, frameTime((clientX - node.getBoundingClientRect().left + node.scrollLeft - LABEL_WIDTH) / pixelsPerSecond))));
  }
  function begin(event: PointerEvent, mode: Gesture["mode"], clip?: TimelineClip) {
    if (event.button !== 0 || gesture.current) return;
    event.preventDefault(); event.stopPropagation();
    onEditStart();
    if (clip) setSelectedId(clip.id);
    const node = viewport.current;
    if (!node) return;
    node.focus({ preventScroll: true });
    node.setPointerCapture(event.pointerId);
    gesture.current = { pointerId: event.pointerId, mode, clip, before: clips, after: clips, x: event.clientX, scroll: node.scrollLeft };
    setDragging(true);
    if (mode === "seek") seek(event.clientX);
  }
  function move(event: PointerEvent) {
    const current = gesture.current;
    const node = viewport.current;
    if (!current || !node || current.pointerId !== event.pointerId) return;
    const rect = node.getBoundingClientRect();
    if (event.clientX > rect.right - 32) node.scrollLeft += 12;
    if (event.clientX < rect.left + LABEL_WIDTH + 16) node.scrollLeft -= 12;
    if (current.mode === "seek") { seek(event.clientX); return; }
    const clip = current.clip!;
    const delta = (event.clientX - current.x + node.scrollLeft - current.scroll) / pixelsPerSecond;
    let next: TimelineClip;
    if (current.mode === "move") {
      let lane = clip.track;
      for (const [index, element] of lanes.current) {
        const bounds = element.getBoundingClientRect();
        if (event.clientY >= bounds.top && event.clientY <= bounds.bottom) lane = index;
      }
      // Audio remains on the audio lane; videos may move between both video lanes.
      lane = clip.kind === "audio" ? 2 : lane === 2 ? clip.track : lane;
      const start = snapping && !event.shiftKey ? snapStart(clip, clip.start + delta, current.before, time, lane, 6 / pixelsPerSecond) : clip.start + delta;
      next = moveClip(clip, start, lane);
    } else {
      next = edgeMode === "stretch" ? stretchClip(clip, current.mode, delta) : trimClip(clip, current.mode, delta);
    }
    current.after = current.before.map((item) => item.id === clip.id ? next : item);
    dispatch({ type: "preview", clips: current.after });
  }
  function finish(cancel = false) {
    const current = gesture.current;
    if (!current) return;
    gesture.current = null;
    setDragging(false);
    if (current.mode !== "seek") {
      dispatch(cancel ? { type: "preview", clips: current.before } : { type: "commit", before: current.before, after: current.after });
    }
    if (viewport.current?.hasPointerCapture(current.pointerId)) viewport.current.releasePointerCapture(current.pointerId);
  }
  function history(type: "undo" | "redo") { onEditStart(); dispatch({ type }); }
  function keyDown(event: KeyboardEvent) {
    if ((event.target as HTMLElement).closest("input, select, textarea")) return;
    if (event.key === "Escape") { event.preventDefault(); finish(true); return; }
    if (gesture.current) return;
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
    <p className="text-xs text-slate-500">拖动片段移动或切换视频轨道；拖动两端裁剪或拉伸。点击标尺定位，Shift 拖动暂时关闭吸附。方向键微调，Delete 删除，Ctrl / ⌘ Z 撤销。</p>
    <div ref={viewport} tabIndex={0} aria-label="可编辑多轨时间线" className="relative overflow-x-auto rounded-lg border border-slate-200 bg-slate-50 outline-none focus:ring-2 focus:ring-cyan-300" style={{ touchAction: "none" }} onPointerMove={move} onPointerUp={() => finish()} onPointerCancel={() => finish(true)} onLostPointerCapture={() => finish(true)}>
      <div style={{ width: width + LABEL_WIDTH, minWidth: "100%" }} className="relative select-none">
        <div className="flex h-8 border-b border-slate-300">
          <div className="sticky left-0 z-30 w-20 shrink-0 bg-slate-100 px-2 py-2 text-[10px] text-slate-500">30 fps</div>
          <div className="relative grow cursor-crosshair" onPointerDown={(event) => begin(event, "seek")}>
            {Array.from({ length: Math.floor(visibleDuration / tickStep) + 1 }, (_, index) => <span key={index} className="pointer-events-none absolute inset-y-0 border-l border-slate-300 pl-1 text-[10px] leading-7 text-slate-500" style={{ left: index * tickStep * pixelsPerSecond }}>{index * tickStep}s</span>)}
          </div>
        </div>
        {[0, 1, 2].map((lane) => <div key={lane} className="flex h-16 border-b border-slate-200 last:border-0">
          <div className="sticky left-0 z-30 flex w-20 shrink-0 items-center bg-slate-100 px-2 text-xs font-semibold text-slate-600">{lane === 2 ? "音频" : `视频 ${lane + 1}`}</div>
          <div ref={(node) => { if (node) lanes.current.set(lane, node); else lanes.current.delete(lane); }} className="relative grow" style={{ backgroundImage: "linear-gradient(to right, #e2e8f0 1px, transparent 1px)", backgroundSize: `${tickStep * pixelsPerSecond}px 100%` }} onPointerDown={(event) => { setSelectedId(null); begin(event, "seek"); }}>
            {clips.filter((clip) => clip.track === lane).map((clip) => <div key={clip.id} role="button" tabIndex={0} aria-label={`${clip.name}，开始 ${clip.start.toFixed(2)} 秒，时长 ${clip.duration.toFixed(2)} 秒`} aria-pressed={selectedId === clip.id} onFocus={() => setSelectedId(clip.id)} onPointerDown={(event) => begin(event, "move", clip)} className={`absolute top-2 flex h-12 cursor-grab items-center overflow-hidden rounded text-white shadow-sm active:cursor-grabbing ${lane === 2 ? "bg-emerald-600" : "bg-cyan-700"} ${selectedId === clip.id ? "z-20 ring-2 ring-amber-400" : "z-10"}`} style={{ left: clip.start * pixelsPerSecond, width: clip.duration * pixelsPerSecond, minWidth: 2 }} title={`${clip.name} · ${clip.duration.toFixed(2)}s · ${clip.playbackRate.toFixed(2)}×`}>
              <button type="button" data-edge="left" aria-label={`调整 ${clip.name} 入点`} className="absolute inset-y-0 left-0 z-10 w-2 cursor-ew-resize border-r border-white/40 bg-white/25 hover:bg-white/50" onPointerDown={(event) => begin(event, "left", clip)} />
              <span className="pointer-events-none truncate px-3 text-xs">{clip.name}<span className="block text-[10px] opacity-75">{clip.duration.toFixed(2)}s · {clip.playbackRate.toFixed(2)}×</span></span>
              <button type="button" data-edge="right" aria-label={`调整 ${clip.name} 出点`} className="absolute inset-y-0 right-0 z-10 w-2 cursor-ew-resize border-l border-white/40 bg-white/25 hover:bg-white/50" onPointerDown={(event) => begin(event, "right", clip)} />
            </div>)}
          </div>
        </div>)}
        <div className="pointer-events-none absolute inset-y-0 z-20 w-px bg-red-500" style={{ left: LABEL_WIDTH + time * pixelsPerSecond }}><div className="absolute -left-1 top-0 h-3 w-2 rounded-b bg-red-500" /></div>
      </div>
    </div>
    {selected && <div className="flex flex-wrap items-center gap-3 rounded border border-slate-200 bg-slate-50 p-3 text-xs">
      <span className="max-w-40 truncate font-semibold">{selected.name}</span>
      <label>开始(秒) <input aria-label="选中片段开始时间" type="number" min={0} step={FRAME} value={Number(selected.start.toFixed(3))} className="w-20 rounded border p-1" onChange={(event) => { const value = Number(event.target.value); if (Number.isFinite(value)) edit((current) => current.map((clip) => clip.id === selected.id ? moveClip(clip, value, clip.track) : clip)); }} /></label>
      <span>源入点 {selected.sourceStart.toFixed(2)}s</span><span>时长 {selected.duration.toFixed(2)}s</span><span>速度 {selected.playbackRate.toFixed(2)}×</span>
    </div>}
  </div>;
}
