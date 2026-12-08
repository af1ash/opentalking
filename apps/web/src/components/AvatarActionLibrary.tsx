import { useEffect, useState } from "react";
import { buildApiUrl } from "../lib/api";
import type { TimelineSource } from "../lib/timelineEditing";

type Props = {
  avatarId: string;
  onAdd: (source: TimelineSource) => void;
  onImport: (file: File) => void;
};

export function AvatarActionLibrary({ avatarId, onAdd, onImport }: Props) {
  const [actions, setActions] = useState<TimelineSource[]>([]);
  const [loading, setLoading] = useState(Boolean(avatarId));
  const [error, setError] = useState("");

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

  return <section className="mt-5 space-y-3" aria-label="形象动作素材">
    <h2 className="text-sm font-semibold">形象动作素材</h2>
    {loading && <p className="text-xs">正在加载动作…</p>}
    {error && <p role="alert" className="text-xs text-red-600">{error}</p>}
    {!loading && !error && !actions.length && <p className="text-xs text-slate-500">{avatarId ? "当前形象还没有动作素材，可导入本地视频。" : "请先选择形象。"}</p>}
    {actions.map(source => <div key={source.id} className="rounded-lg border p-2">
      <video src={source.url} controls muted playsInline preload="metadata" className="aspect-video w-full rounded" />
      <button type="button" className="mt-2 w-full rounded border px-2 py-1 text-left text-xs hover:border-cyan-500" onClick={() => onAdd(source)}>＋ {source.name}</button>
    </div>)}
    {avatarId && <label className="block rounded border p-2 text-xs">导入形象动作视频
      <input className="mt-2 w-full" type="file" accept="video/*" onChange={event => {
        const file = event.target.files?.[0];
        if (file) onImport(file);
        event.target.value = "";
      }} />
    </label>}
  </section>;
}
