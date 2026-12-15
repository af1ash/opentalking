import { forwardRef, useCallback, useEffect, useRef, useState, type VideoHTMLAttributes } from "react";
import { applyPackedAlpha } from "../lib/packedAlpha";

type Props = VideoHTMLAttributes<HTMLVideoElement>;
const maxPreviewEdge = 960;

export const PackedAlphaVideo = forwardRef<HTMLVideoElement, Props>(function PackedAlphaVideo({
  src, poster, controls, className, style, "aria-label": label, ...videoProps
}, forwardedRef) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [paused, setPaused] = useState(true);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const attachVideo = useCallback((node: HTMLVideoElement | null) => {
    videoRef.current = node;
    if (typeof forwardedRef === "function") forwardedRef(node);
    else if (forwardedRef) forwardedRef.current = node;
  }, [forwardedRef]);

  useEffect(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;
    setReady(false);
    setFailed(false);
    const packed = document.createElement("canvas");
    const input = packed.getContext("2d", { willReadFrequently: true });
    const output = canvas.getContext("2d");
    if (!input || !output) {
      setFailed(true);
      return;
    }

    let frameId: number | undefined;
    let hasFrame = false;
    let failed = false;
    let alphaResolved = !poster;
    let premultiplied = false;
    const controller = new AbortController();
    const useVideoFrames = typeof video.requestVideoFrameCallback === "function";

    function cancelFrame() {
      if (frameId === undefined) return;
      if (useVideoFrames) video?.cancelVideoFrameCallback(frameId);
      else cancelAnimationFrame(frameId);
      frameId = undefined;
    }

    function draw() {
      if (failed || !alphaResolved || !video || !canvas || !input || !output || video.readyState < 2) return;
      const sourceWidth = video.videoWidth / 2;
      const sourceHeight = video.videoHeight;
      if (!sourceWidth || !sourceHeight || !canvas.clientWidth || !canvas.clientHeight) return;
      const scale = Math.min(1, canvas.clientWidth / sourceWidth, canvas.clientHeight / sourceHeight,
        maxPreviewEdge / Math.max(sourceWidth, sourceHeight));
      const width = Math.max(1, Math.round(sourceWidth * scale));
      const height = Math.max(1, Math.round(sourceHeight * scale));
      if (canvas.width !== width || canvas.height !== height || packed.width !== width * 2 || packed.height !== height) {
        canvas.width = width;
        canvas.height = height;
        packed.width = width * 2;
        packed.height = height;
      }
      try {
        input.drawImage(video, 0, 0, sourceWidth, sourceHeight, 0, 0, width, height);
        input.drawImage(video, sourceWidth, 0, sourceWidth, sourceHeight, width, 0, width, height);
        const image = input.getImageData(0, 0, width * 2, height);
        applyPackedAlpha(image.data, width, height, premultiplied);
        output.putImageData(image, 0, 0, 0, 0, width, height);
        if (!hasFrame) {
          hasFrame = true;
          setReady(true);
        }
      } catch {
        failed = true;
        setFailed(true);
        cancelFrame();
      }
    }

    function scheduleFrame() {
      if (failed || !video || video.paused || video.ended || frameId !== undefined) return;
      const nextFrame = () => {
        frameId = undefined;
        draw();
        scheduleFrame();
      };
      frameId = useVideoFrames ? video.requestVideoFrameCallback(nextFrame) : requestAnimationFrame(nextFrame);
    }

    video.addEventListener("loadeddata", draw);
    video.addEventListener("seeked", draw);
    video.addEventListener("playing", scheduleFrame);
    video.addEventListener("pause", cancelFrame);
    video.addEventListener("ended", cancelFrame);
    const observer = typeof ResizeObserver === "undefined" ? undefined : new ResizeObserver(draw);
    observer?.observe(canvas);
    if (poster) {
      void fetch(poster, { signal: controller.signal }).then(async (response) => {
        const mode = response.headers.get("X-Preview-Alpha-Mode");
        await response.arrayBuffer();
        return response.ok && mode === "premultiplied";
      }).catch(() => false).then((mode) => {
        if (controller.signal.aborted) return;
        premultiplied = mode;
        alphaResolved = true;
        draw();
      });
    }
    draw();
    scheduleFrame();
    return () => {
      controller.abort();
      cancelFrame();
      observer?.disconnect();
      video.removeEventListener("loadeddata", draw);
      video.removeEventListener("seeked", draw);
      video.removeEventListener("playing", scheduleFrame);
      video.removeEventListener("pause", cancelFrame);
      video.removeEventListener("ended", cancelFrame);
    };
  }, [src, poster]);

  return <div className={className} style={style} aria-label={label}>
    <video crossOrigin="anonymous" {...videoProps} src={src} ref={attachVideo} aria-hidden="true" tabIndex={-1} className="timeline-alpha-source"
      onPlay={(event) => { if (controls) setPaused(false); videoProps.onPlay?.(event); }}
      onPause={(event) => { if (controls) setPaused(true); videoProps.onPause?.(event); }}
      onTimeUpdate={(event) => { if (controls) setTime(event.currentTarget.currentTime); videoProps.onTimeUpdate?.(event); }}
      onLoadedMetadata={(event) => {
        if (controls && Number.isFinite(event.currentTarget.duration)) setDuration(event.currentTarget.duration);
        videoProps.onLoadedMetadata?.(event);
      }} />
    <canvas ref={canvasRef} aria-hidden="true" className="timeline-alpha-surface" />
    {(!ready || failed) && poster && <img src={poster} alt="" className="timeline-alpha-surface" />}
    {failed && <span role="status" className="timeline-alpha-controls">无法合成透明预览</span>}
    {controls && !failed && <div className="timeline-alpha-controls">
      <button type="button" aria-label={paused ? "播放动作预览" : "暂停动作预览"} onClick={() => {
        const video = videoRef.current;
        if (!video) return;
        if (video.paused) void video.play().catch(() => setFailed(true));
        else video.pause();
      }}>{paused ? "▶" : "Ⅱ"}</button>
      <input type="range" aria-label="动作预览进度" min={0} max={duration || 1} step={0.01} value={time}
        disabled={!duration} onChange={(event) => {
          if (videoRef.current) videoRef.current.currentTime = Number(event.target.value);
        }} />
    </div>}
  </div>;
});
