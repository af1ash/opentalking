import { useEffect, useState } from "react";
import { buildApiUrl } from "../lib/api";
import { formatTimelineTime } from "./TimelineTracks";
import type { TimelineSource } from "../lib/timelineEditing";

type Props = {
  avatarId: string;
  avatarName?: string;
  onAdd: (source: TimelineSource) => void;
  onImport: (file: File) => void;
};

export function AvatarActionLibrary({ avatarId, avatarName, onAdd, onImport }: Props) {
  const [actions, setActions] = useState<TimelineSource[]>([]);
  const [loading, setLoading] = useState(Boolean(avatarId));
  const [error, setError] = useState("");
  const [durations, setDurations] = useState<Record<string, number>>({});

  useEffect(() => {
    if (!avatarId) return;
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(buildApiUrl(`/avatars/${encodeURIComponent(avatarId)}/actions`), { signal: controller.signal });
        if (!response.ok) throw new Error();
        const { items }: { items: TimelineSource[] } = await response.json();
        if (!controller.signal.aborted) setActions(items.map(item => ({ ...item, url: buildApiUrl(item.url) })));
      } catch {
        if (!controller.signal.aborted) setError("当前形象的动作素材加载失败。");
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [avatarId]);

  return <section className="mt-3 space-y-2 border-t border-slate-200 pt-3" aria-label="形象动作素材">
    <div className="flex items-center justify-between gap-2">
      <h3 className="truncate text-sm font-semibold">{avatarName ? `${avatarName}的动作素材` : "形象动作素材"}</h3>
      {avatarId && <label className="timeline-button cursor-pointer">导入动作
        <input aria-label="导入形象动作视频" className="sr-only" type="file" accept="video/*" onChange={event => {
          const file = event.target.files?.[0];
          if (file) onImport(file);
          event.target.value = "";
        }} />
      </label>}
    </div>
    {loading && <p role="status" className="text-xs text-slate-500">正在加载动作…</p>}
    {error && <p role="alert" className="text-xs text-red-600">{error}</p>}
    {!loading && !error && !actions.length && <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-500">{avatarId ? "当前形象还没有动作素材，可导入本地视频。" : "请先选择形象。"}</p>}
    <div className="timeline-action-grid">
      {actions.map(source => <article key={source.id} className="timeline-action-card">
        <div className="timeline-action-media">
          <video src={source.url} controls muted playsInline preload="metadata" aria-label={source.name}
            onLoadedMetadata={(event) => {
              const duration = event.currentTarget.duration;
              if (Number.isFinite(duration)) setDurations((current) => ({ ...current, [source.id]: duration }));
            }} />
          {durations[source.id] != null && <span className="timeline-action-duration pointer-events-none">{formatTimelineTime(durations[source.id])}</span>}
        </div>
        <div className="timeline-action-label">
          <span className="truncate" title={source.name}>{source.name}</span>
          <button type="button" className="timeline-button" aria-label={`添加 ${source.name} 到时间线`} onClick={() => onAdd(source)}>＋</button>
        </div>
      </article>)}
    </div>
  </section>;
}
