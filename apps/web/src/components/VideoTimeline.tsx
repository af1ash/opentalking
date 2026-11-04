import { useEffect, useRef, useState, type ReactNode } from "react";
import { buildApiUrl } from "../lib/api";
export type TimelineSource = {
    id: string;
    name: string;
    url: string;
    kind: "video" | "audio";
};
type Clip = TimelineSource & {
    start: number;
    duration: number;
    track: number;
};
type Props = {
    avatarId: string;
    sources: TimelineSource[];
    libraryOnly?: boolean;
    compositionControls?: ReactNode;
    outputSizeLabel?: string;
    onSourceAdded?: (source: TimelineSource) => void;
    previewClassName?: string;
    backgroundColor?: string;
    backgroundUrl?: string;
    avatarLayer?: {
        leftPct: number;
        topPct: number;
        widthPct: number;
        heightPct: number;
    };
};
const button = "rounded border border-slate-200 bg-white px-2 py-1 text-xs hover:border-cyan-500 disabled:opacity-40";
export function VideoTimeline({ avatarId, sources, libraryOnly, onSourceAdded, previewClassName = "aspect-video w-full", backgroundColor, backgroundUrl, avatarLayer, compositionControls, outputSizeLabel }: Props) {
    const [actions, setActions] = useState<TimelineSource[]>([]), [error, setError] = useState(""), [loading, setLoading] = useState(false);
    const [clips, setClips] = useState<Clip[]>([]), [time, setTime] = useState(0), [playing, setPlaying] = useState(false), [track, setTrack] = useState(0);
    const [configurationTab, setConfigurationTab] = useState<"composition" | "timeline">("composition");
    const media = useRef(new Map<string, HTMLMediaElement>());
    const duration = Math.max(0, ...clips.map((clip) => clip.start + clip.duration));
    const clock = useRef({ time: 0, now: 0 });
    const ownedUrls = useRef<string[]>([]);
    useEffect(() => () => ownedUrls.current.forEach((url) => URL.revokeObjectURL(url)), []);
    useEffect(() => {
        if (!libraryOnly || !avatarId)
            return;
        const controller = new AbortController();
        setLoading(true);
        setError("");
        setActions([]);
        fetch(buildApiUrl(`/avatars/${encodeURIComponent(avatarId)}/actions`), { signal: controller.signal }).then(async (response) => { if (!response.ok)
            throw new Error("形象素材加载失败"); return response.json(); }).then((data: {
            items: TimelineSource[];
        }) => setActions(data.items.map((item) => ({ ...item, url: buildApiUrl(item.url) })))).catch((reason: Error) => { if (reason.name !== "AbortError")
            setError(reason.message); }).finally(() => { if (!controller.signal.aborted)
            setLoading(false); });
        return () => controller.abort();
    }, [avatarId, libraryOnly]);
    useEffect(() => {
        if (!playing)
            return;
        let frame: number;
        const tick = (now: number) => { const next = clock.current.time + (now - clock.current.now) / 1000; setTime(Math.min(next, duration)); if (next >= duration)
            setPlaying(false);
        else
            frame = requestAnimationFrame(tick); };
        frame = requestAnimationFrame(tick);
        return () => cancelAnimationFrame(frame);
    }, [playing, duration]);
    useEffect(() => {
        for (const clip of clips) {
            const element = media.current.get(clip.id);
            if (!element)
                continue;
            const active = time >= clip.start && time < clip.start + clip.duration;
            if (active && Math.abs(element.currentTime - (time - clip.start)) > 0.25)
                element.currentTime = Math.max(0, time - clip.start);
            if (playing && active) {
                if (element.paused)
                    void element.play().catch(() => { setError("素材播放失败，请检查文件格式。"); setPlaying(false); });
            }
            else
                element.pause();
        }
    }, [clips, time, playing]);
    async function add(source: TimelineSource) {
        setError("");
        try {
            const length = await new Promise<number>((resolve, reject) => {
                const element = document.createElement(source.kind);
                element.preload = "metadata";
                const timer = window.setTimeout(() => { element.src = ""; reject(new Error("读取素材时长超时")); }, 15000);
                element.onloadedmetadata = () => { clearTimeout(timer); const value = element.duration; element.src = ""; Number.isFinite(value) && value > 0 ? resolve(value) : reject(new Error("素材时长无效")); };
                element.onerror = () => { clearTimeout(timer); reject(new Error("无法读取素材")); };
                element.src = source.url;
            });
            setPlaying(false);
            setClips((current) => { const lane = source.kind === "audio" ? 2 : track; return [...current, { ...source, id: crypto.randomUUID(), duration: length, track: lane, start: Math.max(0, ...current.filter((item) => item.track === lane).map((item) => item.start + item.duration)) }]; });
        }
        catch (reason) {
            setError(reason instanceof Error ? reason.message : "添加失败");
        }
    }
    function importFile(file: File, kind: "audio" | "video") {
        const url = URL.createObjectURL(file);
        ownedUrls.current.push(url);
        const source: TimelineSource = { id: crypto.randomUUID(), name: file.name, kind, url };
        if (libraryOnly)
            onSourceAdded?.(source);
        else
            void add(source);
    }
    if (libraryOnly)
        return <div className="mt-5 space-y-3"><h2 className="text-sm font-semibold">形象素材库</h2>{loading && <p className="text-xs">正在加载…</p>}{error && <p role="alert" className="text-xs text-red-600">{error}</p>}{!loading && !error && !actions.length && <p className="text-xs text-slate-500">当前形象暂无视频素材，可上传本地素材。</p>}{actions.map((source) => <div key={source.id} className="rounded-lg border p-2"><video src={source.url} controls preload="metadata" className="aspect-video w-full rounded"/><p className="my-2 truncate text-xs">{source.name}</p><button className={button} onClick={() => onSourceAdded?.({ ...source, id: crypto.randomUUID() })}>选择素材</button></div>)}<label className="block rounded border p-2 text-xs">导入当前形象视频素材<input className="mt-2 w-full" type="file" accept="video/*" onChange={(event) => { const file = event.target.files?.[0]; if (file)
            importFile(file, "video"); event.target.value = ""; }}/></label></div>;
    const active = clips.filter((clip) => clip.kind === "video" && time >= clip.start && time < clip.start + clip.duration).sort((a, b) => a.track - b.track).at(-1);
    return <section aria-label="画面与时间线编辑" className="mt-4 space-y-3">
    <div className="flex items-center justify-between gap-2"><h3 className="text-sm font-semibold">画布预览</h3><span className="text-xs text-slate-500">{outputSizeLabel}</span></div>
    <div className={`relative mx-auto overflow-hidden rounded bg-slate-950 ${previewClassName}`} style={{ backgroundColor }}>
      {backgroundUrl && <img src={backgroundUrl} alt="背景" className="absolute inset-0 h-full w-full object-cover"/>}
      {!active && avatarId && <img src={buildApiUrl(`/avatars/${encodeURIComponent(avatarId)}/preview`)} alt="形象预览" className="absolute object-contain" style={{ left: `${avatarLayer?.leftPct ?? 0}%`, top: `${avatarLayer?.topPct ?? 0}%`, width: `${avatarLayer?.widthPct ?? 100}%`, height: `${avatarLayer?.heightPct ?? 100}%` }}/>}
      {clips.map((clip) => clip.kind === "audio" ? <audio key={clip.id} src={clip.url} ref={(node) => { if (node)
        media.current.set(clip.id, node);
    else
        media.current.delete(clip.id); }}/> : <video key={clip.id} muted playsInline preload="auto" src={clip.url} ref={(node) => { if (node)
        media.current.set(clip.id, node);
    else
        media.current.delete(clip.id); }} className="absolute object-contain" style={{ display: active?.id === clip.id ? "block" : "none", left: `${avatarLayer?.leftPct ?? 0}%`, top: `${avatarLayer?.topPct ?? 0}%`, width: `${avatarLayer?.widthPct ?? 100}%`, height: `${avatarLayer?.heightPct ?? 100}%` }}/>)}
      {!active && <div className="pointer-events-none absolute inset-x-5 bottom-5 rounded border border-white/35 bg-slate-950/35 px-3 py-1 text-center text-xs font-semibold text-white/80">字幕安全区</div>}
    </div><div className="flex flex-wrap items-center gap-2"><button className={button} disabled={!clips.length} onClick={() => { const start = time >= duration ? 0 : time; setTime(start); clock.current = { time: start, now: performance.now() }; setPlaying(!playing); }}>{playing ? "暂停" : "预览整个视频"}</button><button className={button} onClick={() => { setPlaying(false); setTime(0); }}>回到起点</button><span className="text-xs">{time.toFixed(1)} / {duration.toFixed(1)} 秒</span></div>
    <input aria-label="播放位置" className="w-full" type="range" min={0} max={duration || 1} step="0.01" value={Math.min(time, duration)} onChange={(event) => { setPlaying(false); setTime(Number(event.target.value)); }}/>
    <div role="tablist" aria-label="编辑配置" className="flex gap-2 border-b border-slate-200 pb-2">
      <button id="video-composition-tab" role="tab" aria-selected={configurationTab === "composition"} aria-controls="video-composition-panel" className={`${button} ${configurationTab === "composition" ? "border-cyan-500 text-cyan-700" : ""}`} onClick={() => setConfigurationTab("composition")}>画面构图</button>
      <button id="video-timeline-tab" role="tab" aria-selected={configurationTab === "timeline"} aria-controls="video-timeline-panel" className={`${button} ${configurationTab === "timeline" ? "border-cyan-500 text-cyan-700" : ""}`} onClick={() => setConfigurationTab("timeline")}>时间线配置</button>
    </div>
    <div id="video-composition-panel" role="tabpanel" aria-labelledby="video-composition-tab" hidden={configurationTab !== "composition"}>{compositionControls}</div>
    <div id="video-timeline-panel" role="tabpanel" aria-labelledby="video-timeline-tab" hidden={configurationTab !== "timeline"} className="space-y-3">
    <p className="text-xs text-slate-500">视频原声静音，音频轨道独立播放；视频 2 在重叠时覆盖视频 1。</p>
    <div className="flex items-center gap-2 text-xs"><label>视频目标轨道 <select value={track} onChange={(event) => setTrack(Number(event.target.value))}><option value={0}>视频 1</option><option value={1}>视频 2</option></select></label><label className={button}>导入音频<input type="file" accept="audio/*" className="hidden" onChange={(event) => { const file = event.target.files?.[0]; if (file)
        importFile(file, "audio"); event.target.value = ""; }}/></label></div>
    <div className="flex flex-wrap gap-2">{sources.map((source) => <button key={source.id} className={button} onClick={() => void add(source)}>＋ {source.name}</button>)}</div>
    <div className="overflow-x-auto rounded border bg-slate-50 p-2">{[0, 1, 2].map((lane) => <div key={lane} className="mb-2"><p className="text-xs font-semibold">{lane === 2 ? "音频" : `视频 ${lane + 1}`}</p><div className="relative my-1 h-9 min-w-full bg-slate-200" style={{ width: Math.max(400, duration * 24) }}><div className="absolute inset-y-0 z-10 w-px bg-red-500" style={{ left: time * 24 }}/>{clips.filter((clip) => clip.track === lane).map((clip) => <div key={clip.id} className={`absolute h-9 overflow-hidden rounded px-2 text-xs leading-9 text-white ${lane === 2 ? "bg-emerald-600" : "bg-cyan-700"}`} style={{ left: clip.start * 24, width: clip.duration * 24 }} title={clip.name}>{clip.name}</div>)}</div></div>)}</div>
    {clips.map((clip) => <div key={clip.id} className="flex flex-wrap items-center gap-2 text-xs"><span className="max-w-32 truncate">{clip.name}</span><label>开始(秒) <input aria-label={`${clip.name}开始时间`} className="w-16 rounded border" type="number" min={0} step="0.1" value={clip.start} onChange={(event) => { const start = Math.max(0, Number(event.target.value) || 0); setPlaying(false); setClips((current) => current.map((item) => item.id === clip.id ? { ...item, start } : item)); }}/></label><button className={button} onClick={() => { setPlaying(false); setClips((current) => current.filter((item) => item.id !== clip.id)); }}>移除</button></div>)}
    {!clips.length && <p className="text-xs text-slate-500">选择视频素材或生成口播音频后，点击上方素材添加到轨道。</p>}{error && <p role="alert" className="text-xs text-red-600">{error}</p>}
    </div>
  </section>;
}
