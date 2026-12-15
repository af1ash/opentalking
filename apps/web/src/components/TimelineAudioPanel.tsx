import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { ApiError } from "../lib/api";
import { newClipId } from "../lib/timelineEditing";
import { getLiveTalkVoices, type LiveTalkAudio, type LiveTalkSpeechSettings, type LiveTalkVoice } from "../lib/livetalk";
import type { NarrationBlock as Block } from "../lib/offlineVideoProject";
import type { NarrationAudio, TimelineEditor } from "./VideoTimeline";

type Props = {
  visible: boolean;
  initialText: string;
  initialBlocks?: Block[];
  maxLength: number;
  voiceLabel: string;
  voiceProvider: string;
  voiceSampleUrl?: string;
  settings: ReactNode;
  onTextChange: (text: string) => void;
  onBlocksChange: (blocks: Block[]) => void;
  synthesize: (text: string, settings: LiveTalkSpeechSettings) => Promise<LiveTalkAudio>;
  timeline: RefObject<TimelineEditor>;
};

const blockNumber = (index: number) => String(index + 1).padStart(2, "0");

function newBlock(text = ""): Block {
  return { id: newClipId(), text, duration_factor: 1, emo_alpha: 1, emo_prompt_id: "" };
}

export function TimelineAudioPanel({
  visible, initialText, initialBlocks, maxLength, voiceLabel, voiceProvider, voiceSampleUrl,
  settings, onTextChange, onBlocksChange, synthesize, timeline,
}: Props) {
  const [blocks, setBlocks] = useState(() => initialBlocks?.length ? initialBlocks : [newBlock(initialText)]);
  const [selectedId, setSelectedId] = useState(blocks[0].id);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [menuId, setMenuId] = useState<string | null>(null);
  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [busy, setBusy] = useState("");
  const [playing, setPlaying] = useState("");
  const [voicePlaying, setVoicePlaying] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [emotions, setEmotions] = useState<LiveTalkVoice[]>([]);
  const [emotionError, setEmotionError] = useState(false);
  const mounted = useRef(false);
  const focusId = useRef<string | null>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const voiceAudio = useRef<HTMLAudioElement>(null);
  const url = useRef<string | null>(null);

  useEffect(() => { onBlocksChange(blocks); }, [blocks, onBlocksChange]);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (url.current) URL.revokeObjectURL(url.current);
    };
  }, []);

  useEffect(() => {
    if (!visible) {
      audio.current?.pause();
      voiceAudio.current?.pause();
    }
  }, [visible]);

  useEffect(() => {
    const controller = new AbortController();
    void getLiveTalkVoices("emotion", controller.signal).then((items) => {
      if (!controller.signal.aborted) setEmotions(items);
    }).catch(() => {
      if (!controller.signal.aborted) setEmotionError(true);
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const player = voiceAudio.current;
    setVoicePlaying(false);
    return () => player?.pause();
  }, [voiceSampleUrl]);

  function update(next: Block[]) {
    setBlocks(next);
    setNotice("");
    onTextChange(next.map((block) => block.text.trim()).filter(Boolean).join("\n"));
  }

  function updateBlock(id: string, patch: Partial<Omit<Block, "id">>) {
    update(blocks.map((block) => block.id === id ? { ...block, ...patch } : block));
  }

  function add() {
    const block = newBlock();
    focusId.current = block.id;
    setSelectedId(block.id);
    update([...blocks, block]);
  }

  function move(from: number, to: number) {
    setMenuId(null);
    if (busy || from < 0 || to < 0 || to >= blocks.length || from === to) return;
    const next = [...blocks];
    const [block] = next.splice(from, 1);
    next.splice(to, 0, block);
    update(next);
  }

  function remove(block: Block) {
    setMenuId(null);
    setError("");
    try {
      timeline.current?.removeNarration(block.id);
      const remaining = blocks.filter((item) => item.id !== block.id);
      if (!remaining.length) remaining.push(newBlock());
      setSelectedId((id) => id === block.id ? remaining[0].id : id);
      if (playing === block.id) audio.current?.pause();
      update(remaining);
    } catch (error) {
      if (error instanceof Error) setError(error.message);
    }
  }

  async function run(action: string, work: () => Promise<void>) {
    if (busy) return;
    audio.current?.pause();
    voiceAudio.current?.pause();
    setBusy(action);
    setNotice("");
    setError("");
    try {
      await work();
    } catch (reason) {
      if (mounted.current) setError(reason instanceof ApiError ? reason.detail || reason.message
        : reason instanceof Error ? reason.message : "音频处理失败，请重试。");
    } finally {
      if (mounted.current) setBusy("");
    }
  }

  function toggleVoiceSample() {
    const player = voiceAudio.current;
    if (busy || !voiceSampleUrl || !player) return;
    if (!player.paused) {
      player.pause();
      return;
    }
    audio.current?.pause();
    timeline.current?.pause();
    setError("");
    void player.play().catch((reason: Error) => {
      if (reason.name !== "AbortError" && mounted.current && voiceAudio.current === player) {
        setError("无法播放当前音色的试听文件。");
      }
    });
  }

  function synthesizeBlock({ text, duration_factor, emo_alpha, emo_prompt_id }: Block) {
    return synthesize(text.trim(), { duration_factor, emo_alpha, emo_prompt_id });
  }

  function preview(block: Block) {
    if (playing === block.id) {
      audio.current?.pause();
      return;
    }
    void run(block.id, async () => {
      const { blob } = await synthesizeBlock(block);
      const player = audio.current;
      if (!player || !visible || player.closest("[hidden]")) return;
      timeline.current?.pause();
      if (url.current) URL.revokeObjectURL(url.current);
      url.current = URL.createObjectURL(blob);
      player.src = url.current;
      await player.play();
      if (mounted.current) setPlaying(block.id);
    });
  }

  function generate(selection: Block[], action: string) {
    void run(action, async () => {
      const segments: NarrationAudio[] = [];
      for (const block of selection) {
        const index = blocks.indexOf(block);
        const text = block.text.trim();
        if (!text) continue;
        const generated = await synthesizeBlock(block);
        if (!mounted.current) return;
        segments.push({
          id: block.id, name: `${blockNumber(index)} · ${voiceLabel}`, text,
          ...generated,
        });
      }
      await timeline.current?.setNarration(segments);
      if (!mounted.current) return;
      setNotice(`已更新 ${segments.length} 段配音`);
    });
  }

  return <section className="timeline-studio-card timeline-audio-panel" aria-label="音频生成" hidden={!visible}>
    <header className="timeline-card-heading">
      <h2><span className="timeline-heading-icon" aria-hidden="true">▥</span>音频生成</h2>
      <button type="button" className="timeline-button timeline-add-text" disabled={Boolean(busy)} onClick={add}>＋ 添加文本</button>
    </header>
    <div className="timeline-panel-content timeline-audio-content">
      <div className="timeline-voice">
        <span className="timeline-voice-icon" aria-hidden="true">▥</span>
        <div className="timeline-current-voice">
          <strong title={voiceLabel}>{voiceLabel}</strong>
          <span>{voiceProvider}</span>
        </div>
        <button type="button" className="timeline-button" aria-label={voicePlaying ? "停止音色试听" : "试听当前音色"}
          title={voiceSampleUrl ? "播放音色样本" : "当前音色没有试听文件"}
          disabled={Boolean(busy) || !voiceSampleUrl} onClick={toggleVoiceSample}>{voicePlaying ? "Ⅱ" : "▶"}</button>
        <button type="button" className="timeline-button" aria-expanded={voiceOpen}
          onClick={() => setVoiceOpen(!voiceOpen)}>切换音色 <span aria-hidden="true">{voiceOpen ? "▴" : "▾"}</span></button>
      </div>
      {voiceOpen && <fieldset disabled={Boolean(busy)} className="timeline-voice-settings">{settings}</fieldset>}
      {emotionError && <p role="status" className="text-xs text-amber-700">暂时无法加载情绪参考。</p>}
      <div className="timeline-text-list">
        {blocks.map((block, index) => {
          const label = `文本 ${blockNumber(index)}`;
          return <article key={block.id} className="timeline-text-card" data-selected={selectedId === block.id} data-dragging={draggedId === block.id}
            aria-label={label} onFocus={() => setSelectedId(block.id)}
            onDragOver={(event) => { if (draggedId && !busy) event.preventDefault(); }}
            onDrop={(event) => {
              if (!draggedId || busy) return;
              event.preventDefault();
              move(blocks.findIndex((item) => item.id === draggedId), index);
              setDraggedId(null);
            }}>
            <div className="timeline-text-heading">
              <span className="timeline-text-handle" draggable={!busy} title="拖动调整顺序" aria-hidden="true"
                onDragStart={(event) => {
                  event.dataTransfer.effectAllowed = "move";
                  event.dataTransfer.setData("text/plain", block.id);
                  setSelectedId(block.id);
                  setDraggedId(block.id);
                }} onDragEnd={() => setDraggedId(null)}>⠿</span>
              <h3>{label}</h3>
              <button type="button" className="timeline-button" aria-label={`${label}的操作`} aria-expanded={menuId === block.id}
                disabled={Boolean(busy)} onClick={() => setMenuId(menuId === block.id ? null : block.id)}>⋯</button>
              {menuId === block.id && <div className="timeline-text-menu">
                <button type="button" className="timeline-button" disabled={index === 0} onClick={() => move(index, index - 1)}>上移</button>
                <button type="button" className="timeline-button" disabled={index === blocks.length - 1} onClick={() => move(index, index + 1)}>下移</button>
                <button type="button" className="timeline-button" onClick={() => remove(block)}>删除</button>
              </div>}
            </div>
            <textarea aria-label={label} value={block.text} rows={2} maxLength={maxLength} placeholder="输入配音文案" disabled={Boolean(busy)}
              ref={(node) => {
                if (node && focusId.current === block.id) {
                  focusId.current = null;
                  node.focus();
                }
              }}
              onChange={(event) => updateBlock(block.id, { text: event.target.value })} />
            <div className="timeline-text-controls">
              <label title="duration_factor（时长系数）">语速
                <input aria-label={`${label}语速`} type="range" min={0.5} max={2} step={0.05}
                  value={block.duration_factor} disabled={Boolean(busy)}
                  onChange={(event) => updateBlock(block.id, { duration_factor: Number(event.target.value) })} />
                <output>{block.duration_factor.toFixed(2)}</output>
              </label>
              <button type="button" className="timeline-button" aria-label={playing === block.id ? `停止试听${label}` : `试听${label}`}
                disabled={Boolean(busy) || !block.text.trim()} onClick={() => preview(block)}>{playing === block.id ? "Ⅱ" : "▶"}</button>
              <button type="button" className="timeline-button" title={`生成或更新${label}的配音`} aria-label={`生成或更新${label}的配音`}
                disabled={Boolean(busy) || !block.text.trim()} onClick={() => generate([block], block.id)}>↻</button>
            </div>
            <label className="timeline-text-setting">情绪权重
              <input aria-label={`${label}情绪权重`} type="range" min={0} max={1} step={0.05}
                value={block.emo_alpha} disabled={Boolean(busy)}
                onChange={(event) => updateBlock(block.id, { emo_alpha: Number(event.target.value) })} />
              <output>{block.emo_alpha.toFixed(2)}</output>
            </label>
            <label className="timeline-text-setting">情绪参考
              <select aria-label={`${label}情绪参考`} value={block.emo_prompt_id} disabled={Boolean(busy)}
                onChange={(event) => updateBlock(block.id, { emo_prompt_id: event.target.value })}>
                <option value="">无</option>
                {block.emo_prompt_id && !emotions.some((emotion) => emotion.id === block.emo_prompt_id) &&
                  <option value={block.emo_prompt_id}>已保存的情绪参考</option>}
                {emotions.map((emotion) => <option key={emotion.id} value={emotion.id}>{emotion.name}</option>)}
              </select>
            </label>
          </article>;
        })}
      </div>
    </div>
    <footer className="timeline-audio-footer">
      {error && <p className="mb-2 text-xs text-red-700" role="alert">{error}</p>}
      {notice && <p className="mb-2 text-xs text-emerald-700" role="status">{notice}</p>}
      <button type="button" className="timeline-primary w-full" disabled={Boolean(busy) || blocks.every((block) => !block.text.trim())}
        onClick={() => generate(blocks, "all")}>{busy === "all" ? "正在生成全部配音…" : busy ? "正在处理音频…" : "全部生成音频"}</button>
    </footer>
    {voiceSampleUrl && <audio key={voiceSampleUrl} ref={voiceAudio} src={voiceSampleUrl} preload="none"
      onPlay={() => setVoicePlaying(true)} onEnded={() => setVoicePlaying(false)} onPause={() => setVoicePlaying(false)} />}
    <audio ref={audio} onEnded={() => setPlaying("")} onPause={() => setPlaying("")} />
  </section>;
}
