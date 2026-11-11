import type { Plugin } from "vite";
import { themeOmniclipCss } from "./omniclipTheme";

/** The upstream main module starts a standalone router at import time.
 * Expose its editor view instead, including for context.ts's circular import. */
export function omniclipComponent(): Plugin {
  return {
    name: "omniclip-component",
    enforce: "pre",
    transform(source, id) {
      const themed = id.includes("/@omnimedia/omniclip/") || id.includes("/@benev/construct/");
      if (themed && id.split("?")[0].endsWith(".js") && /css\s*`/.test(source)) {
        source = source.replace(/(css\s*`)([\s\S]*?)(`)/g, (_, open, css, close) => open + themeOmniclipCss(css) + close);
        if (!id.endsWith("/@omnimedia/omniclip/x/main.js")) return source;
      }
      if (id.endsWith("/@omnimedia/omniclip/x/context/controllers/shortcuts/controller.js")) {
        return source.replace('this.handleEvent(e, omnislate.context.state)', 'document.querySelector("[data-omniclip-active]") && this.handleEvent(e, omnislate.context.state)');
      }
      if (id.includes("/@omnimedia/omniclip/") && id.split("?")[0].endsWith("/index.css")) {
        return themeOmniclipCss(source.replace(/@import url\(\.\.\/assets[^;]+;/g, ""));
      }
      if (!id.replaceAll("\\", "/").endsWith("/@omnimedia/omniclip/x/main.js")) return;
      const start = source.indexOf("posthog.init(");
      const end = source.indexOf("const IS_TEST_ENV", start);
      const router = source.indexOf("const router = new HashRouter(");
      if (start < 0 || end < 0 || router < 0) throw new Error("Unsupported Omniclip entry; review component adapter");
      return source.slice(0, start) + source.slice(end, router) + `
let editorContext;
export function mountEditor(host, projectId) {
  if (!registered) {
    register_to_dom({OmniTimeline, OmniText, OmniMedia, ConstructEditor, OmniFilters, OmniTransitions, OmniAnim});
    registered = true;
  }
  const context = editorContext ??= setupContext(projectId);
  const view = VideoEditor(context)();
  import('@benev/slate').then(({render}) => { if (host.isConnected) render(view, host); });
}
`;
    },
  };
}
