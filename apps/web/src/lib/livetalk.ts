import { apiGet, apiPostBlob, apiPostForm, buildApiUrl, type ExportVideoItem } from "./api";
import type { TimelineSource } from "./timelineEditing";

const route = "/offline-video/livetalk";

export type LiveTalkVoice = { id: string; name: string; description?: string | null; sample_url: string | null };
export type LiveTalkAvatar = { id: string; name: string; width: number | null; height: number | null; preview_url: string | null };
export type LiveTalkAction = TimelineSource & { origin: "livetalk_action"; duration?: number | null };
export type LiveTalkModel = "musetalk" | "latentsync";
export const LIVETALK_VIDEO_MODELS: LiveTalkModel[] = ["musetalk", "latentsync"];

export async function getLiveTalkAvatars(signal: AbortSignal): Promise<LiveTalkAvatar[]> {
  const { items } = await apiGet<{ items: LiveTalkAvatar[] }>(`${route}/avatars`, { signal });
  return items.map((item) => ({ ...item, preview_url: item.preview_url ? buildApiUrl(item.preview_url) : null }));
}

export async function getLiveTalkActions(avatarId: string, signal: AbortSignal): Promise<LiveTalkAction[]> {
  const { items } = await apiGet<{ items: Omit<LiveTalkAction, "origin">[] }>(`${route}/avatars/${encodeURIComponent(avatarId)}/actions`, { signal });
  return items.map((item) => ({ ...item, origin: "livetalk_action", url: buildApiUrl(item.url) }));
}

export async function getLiveTalkVoices(): Promise<LiveTalkVoice[]> {
  const result = await apiGet<{ items: LiveTalkVoice[] }>(`${route}/voices`);
  return result.items;
}

export function synthesizeLiveTalkAudio(text: string, voiceId: string): Promise<Blob> {
  return apiPostBlob(`${route}/audio`, { text, voice_id: voiceId });
}

export function createLiveTalkVideo(input: {
  avatarId: string;
  avatarName: string | null;
  title: string;
  model: LiveTalkModel;
  audioFile: File;
  timeline: string;
}): Promise<ExportVideoItem> {
  const form = new FormData();
  form.set("avatar_id", input.avatarId);
  form.set("avatar_name", input.avatarName ?? "");
  form.set("model", input.model);
  form.set("title", input.title);
  form.set("audio_file", input.audioFile);
  form.set("timeline", input.timeline);
  return apiPostForm<ExportVideoItem>(`${route}/video`, form);
}
