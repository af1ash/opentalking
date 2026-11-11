import { useEffect, useRef, useState } from "react";

let runtime: Promise<unknown> | undefined;
function loadRuntime() {
  return runtime ??= (async () => {
    // Upstream compositor and filters require these browser globals in order.
    for (const url of [
      "https://cdn.jsdelivr.net/npm/pixi.js@7.4.2/dist/pixi.min.js",
      "https://cdn.jsdelivr.net/npm/pixi-filters@5.3.0/dist/browser/pixi-filters.min.js",
      "https://cdn.jsdelivr.net/npm/@pixi/graphics-extras@7.1.4/dist/graphics-extras.min.js",
      "https://cdn.jsdelivr.net/npm/@pixi-essentials/object-pool@1.0.1/dist/pixi-object-pool.js",
      "https://cdn.jsdelivr.net/npm/@pixi-essentials/bounds@3.0.0/dist/bounds.js",
      "https://cdn.jsdelivr.net/npm/@pixi-essentials/transformer@3.0.2/dist/transformer.js",
      "https://cdn.jsdelivr.net/npm/@shoelace-style/shoelace@2.20.0/cdn/shoelace.js",
    ]) await new Promise<void>((resolve, reject) => {
      const script = document.createElement("script");
      script.src = url;
      if (url.endsWith("shoelace.js")) script.type = "module";
      script.onload = () => resolve();
      script.onerror = () => reject(new Error(`无法加载编辑器依赖：${url}`));
      document.head.append(script);
    });
  })();
}

export function OmniclipWorkspace() {
  const host = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    const element = host.current!;
    const shadow = element.shadowRoot ?? element.attachShadow({ mode: "open" });
    void (async () => {
      await loadRuntime();
      const [editor, styles] = await Promise.all([
        import("@omnimedia/omniclip/x/main.js"),
        import("@omnimedia/omniclip/x/index.css?inline"),
      ]);
      if (cancelled) return;
      const style = document.createElement("style");
      style.textContent = styles.default + `
        :host { display: block; width: 100%; height: 100%; min-height: 0; color: #0f172a; background: #f8fafc; font-family: ui-sans-serif, system-ui, sans-serif; }
        .opentalking-editor-mount { width: 100%; height: 100%; min-height: 0; }
        .opentalking-editor-mount > slate-view { display: block; width: 100%; height: 100%; }
        .editor { display: flex; flex-direction: column; width: 100%; height: 100%; min-height: 0; overflow: hidden; }
        .editor-header { flex: 0 0 auto; }
        .editor-header { color: #334155; }
        .editor-header button { color: #0e7490; background: #ecfeff; border: 1px solid #a5f3fc; border-radius: 6px; }
        .editor-header input { color: #0f172a; background: #ffffff; border-color: #e2e8f0; }
        construct-editor { --alpha: #0891b2; --bravo: #06b6d4; --charlie: #0e7490; --bg-a: #ffffff; --bg-b: #e2e8f0; --bg-c: #f1f5f9; color: #334155; }
        construct-editor { display: block; flex: 1 1 0; width: 100%; height: auto; min-height: 0; }
      `;
      const theme = document.createElement("link");
      theme.rel = "stylesheet";
      theme.href = "https://cdn.jsdelivr.net/npm/@shoelace-style/shoelace@2.20.0/cdn/themes/light.css";
      const mount = document.createElement("div");
      mount.className = "sl-theme-light opentalking-editor-mount";
      mount.style.height = "100%";
      shadow.replaceChildren(style, theme, mount);
      editor.mountEditor(mount, "opentalking-omniclip");
    })().catch((reason: unknown) => { if (!cancelled) setError(String(reason)); });
    return () => { cancelled = true; shadow.replaceChildren(); };
  }, []);
  return <main className="relative h-[calc(100dvh-3.5rem)] min-h-0 w-full overflow-hidden bg-slate-50">
    {error && <p role="alert" className="p-4 text-red-300">{error}</p>}
    <div ref={host} data-omniclip-active className="h-full" />
  </main>;
}
