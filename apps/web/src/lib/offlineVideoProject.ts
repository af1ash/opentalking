import { apiGet, buildApiDownloadUrl, buildApiUrl, type ExportVideoItem } from "./api";
import { getLiveTalkActions, type LiveTalkAvatar, type LiveTalkModel, type LiveTalkSpeechSettings, type LiveTalkVideoFormat } from "./livetalk";
import type { TimelineClip, TimelineFps, TimelineSource } from "./timelineEditing";

export type NarrationBlock = LiveTalkSpeechSettings & { id: string; text: string; emo_prompt_id: string };
export type OfflineAspectRatio = "16:9" | "9:16" | "1:1";

type TimelineState<Clip, Source> = {
  clips: Clip[];
  imports: Source[];
  track: number;
  locked: number[];
};

export type EditableTimeline = TimelineState<TimelineClip, TimelineSource>;
type SavedSource<T> = Omit<T, "url" | "posterUrl"> & { mediaKey?: string };

export type OfflineVideoProject = {
  version: 1;
  title: string;
  avatar: Omit<LiveTalkAvatar, "poster_url">;
  voiceId: string;
  model: LiveTalkModel;
  output: { aspectRatio: OfflineAspectRatio; resolution: number; fps?: TimelineFps; format?: LiveTalkVideoFormat };
  composition: {
    backgroundId: string | null;
    backgroundColor: string | null;
    avatarAdjust: { x: number; y: number; scale: number };
    anchor: "left" | "center" | "right" | "bottom";
    fit: "contain" | "cover";
    baseScale: number;
  };
  blocks: NarrationBlock[];
  timeline: TimelineState<SavedSource<TimelineClip>, SavedSource<TimelineSource>>;
};

export type SavedOfflineVideo = { video: ExportVideoItem; project: OfflineVideoProject };

const liveTalkRoute = "/offline-video/livetalk";
const projectRoute = (exportId: string) => `/exports/videos/${encodeURIComponent(exportId)}/project`;

export async function loadOfflineVideoProject(exportId: string, signal: AbortSignal): Promise<SavedOfflineVideo> {
  const saved = await apiGet<SavedOfflineVideo>(projectRoute(exportId), { signal });
  const { clips } = saved.project.timeline;
  if (clips.some((clip) => clip.origin === "livetalk_action" && clip.packedAlpha === undefined)) {
    const actions = await getLiveTalkActions(saved.project.avatar.id, signal).catch(() => []);
    const formats = new Map(actions.map((action) => [action.id, action.packedAlpha]));
    for (const clip of clips) {
      if (clip.origin === "livetalk_action" && clip.packedAlpha === undefined) {
        clip.packedAlpha = formats.get(clip.sourceId);
      }
    }
  }
  return saved;
}

export async function archiveProjectTimeline({ clips, imports, track, locked }: EditableTimeline) {
  const sources = new Map<string, { key: string; name: string }>();
  function archive<T extends TimelineSource>(source: T): SavedSource<T> {
    const { url, posterUrl, ...data } = source;
    if (source.origin !== "narration" && source.origin !== "local_file") return data;
    let media = sources.get(url);
    if (!media) {
      media = { key: String(sources.size), name: source.name };
      sources.set(url, media);
    }
    return { ...data, mediaKey: media.key };
  }

  const timeline = { clips: clips.map(archive), imports: imports.map(archive), track, locked };
  const media = await Promise.all(Array.from(sources, async ([url, { key, name }]) => {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`无法保存项目素材「${name}」。`);
    return { key, blob: await response.blob() };
  }));
  return { timeline, media };
}

export function restoreProjectTimeline(saved: SavedOfflineVideo): EditableTimeline {
  function restore<T extends TimelineSource>({ mediaKey, ...source }: SavedSource<T>, sourceId: string) {
    const id = encodeURIComponent(sourceId);
    if (mediaKey !== undefined) {
      return { ...source, url: buildApiUrl(`${projectRoute(saved.video.id)}/media/${encodeURIComponent(mediaKey)}`) };
    }
    if (source.origin === "livetalk_action") {
      const action = `${liveTalkRoute}/actions/${id}`;
      return { ...source, url: buildApiUrl(`${action}/media`), posterUrl: buildApiUrl(`${action}/poster`) };
    }
    return { ...source, url: buildApiDownloadUrl(`/exports/videos/${id}/download`) };
  }

  const { clips, imports, track, locked } = saved.project.timeline;
  return {
    clips: clips.map((clip) => restore<TimelineClip>(clip, clip.sourceId)),
    imports: imports.map((source) => restore<TimelineSource>(source, source.id)),
    track,
    locked,
  };
}
