import { useState } from "react";

export function MediaPoster({ url, className = "" }: { url?: string | null; className?: string }) {
  const [failedUrl, setFailedUrl] = useState<string>();
  return <span className={`timeline-media-poster ${className}`}>
    {url && url !== failedUrl
      ? <img src={url} alt="" loading="lazy" decoding="async" onError={() => setFailedUrl(url)} />
      : <span aria-hidden="true">暂无封面</span>}
  </span>;
}
