import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { ApiError } from "../lib/api";
import { newClipId } from "../lib/timelineEditing";
import type { NarrationAudio, TimelineEditor } from "./VideoTimeline";

type Block = { id: string; text: string; rate: number };
type Props = {
  visible: boolean;
  initialText: string;
  maxLength: number;
  voiceLabel: string;
  voiceProvider: string;
  voiceSampleUrl?: string;
  settings: ReactNode;
  onTextChange: (text: string) => void;
  synthesize: (text: string) => Promise<Blob>;
  timeline: RefObject<TimelineEditor>;
};

const RATES = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];
const blockNumber = (index: number) => String(index + 1).padStart(2, "0");

function newBlock(text = ""): Block {
  return { id: newClipId(), text, rate: 1 };
}

export function TimelineAudioPanel({
  visible, initialText, maxLength, voiceLabel, voiceProvider, voiceSampleUrl, settings, onTextChange, synthesize, timeline,
}: Props) {
  const [blocks, setBlocks] = useState(() => [newBlock(initialText)]);
  const [selectedId, setSelectedId] = useState(blocks[0].id);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [menuId, setMenuId] = useState<string | null>(null);
  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [busy, setBusy] = useState("");
  const [playing, setPlaying] = useState("");
  const [voicePlaying, setVoicePlaying] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const mounted = useRef(false);
  const focusId = useRef<string | null>(null);
  const generated = useRef(new Map<string, { text: string; synthesize: Props["synthesize"]; blob: Blob }>());
  const audio = useRef<HTMLAudioElement>(null);
  const voiceAudio = useRef<HTMLAudioElement>(null);
  const url = useRef<string | null>(null);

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
    const player = voiceAudio.current;
    setVoicePlaying(false);
    return () => player?.pause();
  }, [voiceSampleUrl]);

  function update(next: Block[]) {
    setBlocks(next);
    setNotice("");
    onTextChange(next.map((block) => block.text.trim()).filter(Boolean).join("\n"));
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
      generated.current.delete(block.id);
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

  function preview(id: string, text: string, rate: number) {
    if (playing === id) {
      audio.current?.pause();
      return;
    }
    void run(id, async () => {
      const script = text.trim();
      const cached = generated.current.get(id);
      const blob = cached?.text === script && cached.synthesize === synthesize ? cached.blob : await synthesize(script);
      const player = audio.current;
      if (!player || !visible || player.closest("[hidden]")) return;
      timeline.current?.pause();
      if (url.current) URL.revokeObjectURL(url.current);
      url.current = URL.createObjectURL(blob);
      player.src = url.current;
      player.playbackRate = rate;
      await player.play();
      if (mounted.current) setPlaying(id);
    });
  }

  function generate(selection: Block[], action: string) {
    void run(action, async () => {
      const segments: NarrationAudio[] = [];
      for (const block of selection) {
        const index = blocks.indexOf(block);
        if (!block.text.trim()) continue;
        segments.push({
          id: block.id, name: `${blockNumber(index)} · ${voiceLabel}`, playbackRate: block.rate,
          blob: await synthesize(block.text.trim()),
        });
        if (!mounted.current) return;
      }
      await timeline.current?.setNarration(segments);
      if (!mounted.current) return;
      for (const segment of segments) {
        const script = selection.find((block) => block.id === segment.id)?.text.trim() ?? "";
        generated.current.set(segment.id, { text: script, synthesize, blob: segment.blob });
      }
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
              onChange={(event) => update(blocks.map((item) => item.id === block.id ? { ...item, text: event.target.value } : item))} />
            <div className="timeline-text-controls">
              <label>语速 <select aria-label={`${label}语速`} value={block.rate} disabled={Boolean(busy)}
                onChange={(event) => update(blocks.map((item) => item.id === block.id ? { ...item, rate: Number(event.target.value) } : item))}>
                {RATES.map((rate) => <option key={rate} value={rate}>{rate === 1 ? "1.0" : rate}×</option>)}
              </select></label>
              <button type="button" className="timeline-button" aria-label={playing === block.id ? `停止试听${label}` : `试听${label}`}
                disabled={Boolean(busy) || !block.text.trim()} onClick={() => preview(block.id, block.text, block.rate)}>{playing === block.id ? "Ⅱ" : "▶"}</button>
              <button type="button" className="timeline-button" title={`生成或更新${label}的配音`} aria-label={`生成或更新${label}的配音`}
                disabled={Boolean(busy) || !block.text.trim()} onClick={() => generate([block], block.id)}>↻</button>
            </div>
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
