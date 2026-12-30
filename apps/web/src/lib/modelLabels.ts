const MODEL_LABELS: Record<string, string> = {
  flashhead: "FlashHead",
  fasterliveportrait: "FasterLivePortrait",
  flashtalk: "FlashTalk",
  mock: "轻量模式",
  feathertalk: "FeatherTalk",
  ditto_talkhead: "Ditto",
  musetalk: "MuseTalk",
  quicktalk: "QuickTalk",
  latentsync: "LatentSync",
  wav2lip: "Wav2Lip",
};

export function modelLabel(modelId: string): string {
  return MODEL_LABELS[modelId] ?? modelId;
}
