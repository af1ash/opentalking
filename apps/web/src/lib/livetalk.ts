import { apiGet, apiPostBlob, apiPostForm, type ExportVideoItem } from "./api";

const route = "/offline-video/livetalk";

export type LiveTalkVoice = { id: string; name: string; description?: string | null; sample_url: string | null };
export type LiveTalkModel = "musetalk" | "latentsync";
export const LIVETALK_VIDEO_MODELS: LiveTalkModel[] = ["musetalk", "latentsync"];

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
  audio: { file: File } | { text: string; voiceId: string };
}): Promise<ExportVideoItem> {
  const form = new FormData();
  form.set("avatar_id", input.avatarId);
  form.set("avatar_name", input.avatarName ?? "");
  form.set("model", input.model);
  form.set("title", input.title);
  if ("file" in input.audio) {
    form.set("audio_file", input.audio.file);
  } else {
    form.set("text", input.audio.text);
    form.set("voice_id", input.audio.voiceId);
  }
  return apiPostForm<ExportVideoItem>(`${route}/video`, form);
}
