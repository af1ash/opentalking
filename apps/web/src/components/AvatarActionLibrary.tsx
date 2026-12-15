import { useEffect, useState } from "react";
import { getLiveTalkActions, type LiveTalkAction } from "../lib/livetalk";
import { formatTimelineTime } from "./TimelineTracks";
import { FRAME, type TimelineSource } from "../lib/timelineEditing";
import { MediaPoster } from "./MediaPoster";
import { PackedAlphaVideo } from "./PackedAlphaVideo";

type Props = {
  avatarId: string;
  avatarName?: string;
  onAdd: (source: TimelineSource) => void;
  onImport: (file: File) => void;
};

export function AvatarActionLibrary({ avatarId, avatarName, onAdd, onImport }: Props) {
  const [actions, setActions] = useState<LiveTalkAction[]>([]);
  const [loading, setLoading] = useState(Boolean(avatarId));
  const [error, setError] = useState("");
  const [durations, setDurations] = useState<Record<string, number>>({});
  const [playingId, setPlayingId] = useState<string | null>(null);

  useEffect(() => {
    if (!avatarId) return;
    const controller = new AbortController();
    async function load() {
      try {
        const items = await getLiveTalkActions(avatarId, controller.signal);
        if (!controller.signal.aborted) setActions(items);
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
      {actions.map(source => {
        const duration = source.sourceDuration ?? durations[source.id];
        const playing = playingId === source.id;
        const Preview = source.packedAlpha ? PackedAlphaVideo : "video";
        return <article key={source.id} className="timeline-action-card">
          <div className="timeline-action-media">
            {playing
              ? <Preview src={source.url} poster={source.posterUrl} controls autoPlay muted playsInline aria-label={source.name}
                  className={source.packedAlpha ? "absolute inset-0" : undefined}
                  onEnded={() => setPlayingId(null)}
                  onError={() => {
                    setPlayingId(null);
                    setError(`无法播放「${source.name}」的预览。`);
                  }}
                  onLoadedMetadata={(event) => {
                    const measured = event.currentTarget.duration;
                    if (Number.isFinite(measured) && measured >= FRAME) {
                      setDurations((current) => ({ ...current, [source.id]: measured }));
                    }
                  }} />
              : <button type="button" className="timeline-action-cover" aria-label={`预览 ${source.name}`} onClick={() => {
                  setError("");
                  setPlayingId(source.id);
                }}>
                  <MediaPoster url={source.posterUrl} className="h-full w-full" />
                  <span className="timeline-action-play" aria-hidden="true">▶</span>
                  {duration != null && <span className="timeline-action-duration">{formatTimelineTime(duration)}</span>}
                </button>}
          </div>
          <div className="timeline-action-label">
            <span className="truncate" title={source.name}>{source.name}</span>
            <div className="flex shrink-0 gap-1">
              {playing && <button type="button" className="timeline-button" aria-label={`关闭 ${source.name} 的预览`} onClick={() => setPlayingId(null)}>×</button>}
              <button type="button" className="timeline-button" aria-label={`添加 ${source.name} 到时间线`}
                onClick={() => onAdd({ ...source, sourceDuration: duration })}>＋</button>
            </div>
          </div>
        </article>;
      })}
    </div>
  </section>;
}
