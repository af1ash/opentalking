import { apiGet, apiPostForm, apiPostResponse, buildApiUrl, type ExportVideoItem } from "./api";
import type { NarrationSourceMetadata, TimelineSource } from "./timelineEditing";
import type { OfflineVideoProject } from "./offlineVideoProject";

const route = "/offline-video/livetalk";

export type LiveTalkVoice = { id: string; name: string; description?: string | null; sample_url: string | null };
export type LiveTalkAvatar = { id: string; name: string; width: number | null; height: number | null; poster_url: string | null };
export type LiveTalkAction = TimelineSource & { origin: "livetalk_action" };
type LiveTalkActionItem = Pick<TimelineSource, "id" | "name" | "kind" | "url"> & {
  duration?: number | null;
  poster_url?: string;
  packed_alpha?: boolean | null;
};
export type LiveTalkModel = "musetalk" | "latentsync";
export const LIVETALK_VIDEO_MODELS: LiveTalkModel[] = ["musetalk", "latentsync"];
export const LIVETALK_VIDEO_FORMATS = ["mov", "mkv", "mp4"] as const;
export type LiveTalkVideoFormat = (typeof LIVETALK_VIDEO_FORMATS)[number];

export async function getLiveTalkAvatars(signal: AbortSignal) {
  const { items, video_models } = await apiGet<{ items: LiveTalkAvatar[]; video_models?: LiveTalkModel[] }>(
    `${route}/avatars`, { signal },
  );
  return {
    avatars: items.map((item) => ({ ...item, poster_url: item.poster_url ? buildApiUrl(item.poster_url) : null })),
    videoModels: video_models?.length ? video_models : LIVETALK_VIDEO_MODELS,
  };
}

export async function getLiveTalkActions(avatarId: string, signal: AbortSignal): Promise<LiveTalkAction[]> {
  const { items } = await apiGet<{ items: LiveTalkActionItem[] }>(`${route}/avatars/${encodeURIComponent(avatarId)}/actions`, { signal });
  return items.map(({ duration, poster_url, packed_alpha, ...item }) => ({
    ...item,
    origin: "livetalk_action",
    url: buildApiUrl(item.url),
    posterUrl: poster_url ? buildApiUrl(poster_url) : undefined,
    packedAlpha: packed_alpha ?? undefined,
    sourceDuration: typeof duration === "number" && Number.isFinite(duration) && duration > 0 ? duration : undefined,
  }));
}

export async function getLiveTalkVoices(materialType: "timbre" | "emotion" = "timbre", signal?: AbortSignal): Promise<LiveTalkVoice[]> {
  const result = await apiGet<{ items: LiveTalkVoice[] }>(`${route}/voices?material_type=${materialType}`, { signal });
  return result.items;
}

export type LiveTalkAudio = { blob: Blob; audioMetadata: NarrationSourceMetadata };
export type LiveTalkSpeechSettings = {
  duration_factor: number;
  emo_alpha: number;
  emo_prompt_id?: string;
};

export async function synthesizeLiveTalkAudio(text: string, voiceId: string, settings: LiveTalkSpeechSettings): Promise<LiveTalkAudio> {
  const params = { ...settings, emo_prompt_id: settings.emo_prompt_id || undefined };
  const response = await apiPostResponse(`${route}/audio`, { text, voice_id: voiceId, ...params });
  const audioId = response.headers.get("X-Offline-Audio-Id") ?? response.headers.get("X-LiveTalk-Audio-Id");
  const modelName = response.headers.get("X-Offline-TTS-Model") ?? response.headers.get("X-LiveTalk-TTS-Model");
  if (!audioId || !modelName) throw new Error("离线音频响应缺少素材记录。");
  const blob = await response.blob();
  return {
    blob,
    audioMetadata: { audio_id: audioId, voice_id: voiceId, model_name: modelName, mime_type: blob.type, ...params },
  };
}

export function createLiveTalkVideo(input: {
  avatarId: string;
  avatarName: string | null;
  title: string;
  model: LiveTalkModel;
  videoFormat: LiveTalkVideoFormat;
  audioFile: File;
  message: string;
  voiceId: string;
  timeline: string;
  project: OfflineVideoProject;
  projectMedia: readonly { key: string; blob: Blob }[];
}): Promise<ExportVideoItem> {
  const form = new FormData();
  form.set("avatar_id", input.avatarId);
  form.set("avatar_name", input.avatarName ?? "");
  form.set("model", input.model);
  form.set("vformat", input.videoFormat);
  form.set("title", input.title);
  form.set("audio_file", input.audioFile);
  form.set("message", input.message);
  form.set("voice", input.voiceId);
  form.set("timeline", input.timeline);
  form.set("project", JSON.stringify(input.project));
  for (const { key, blob } of input.projectMedia) form.append("project_media", blob, key);
  return apiPostForm<ExportVideoItem>(`${route}/video`, form);
}
