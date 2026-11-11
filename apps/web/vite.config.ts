import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { omniclipComponent } from "./integrations/omniclip";
import { fileURLToPath, URL } from "node:url";

const backendPort = process.env.VITE_BACKEND_PORT ?? "8000";
const repoRoot = fileURLToPath(new URL("../../", import.meta.url));
const allowedHosts = [".pod.compshare.cn"];
const apiProxy = {
  target: `http://127.0.0.1:${backendPort}`,
  changeOrigin: true,
  ws: true,
  rewrite: (p: string) => p.replace(/^\/api/, ""),
  // SSE (EventSource) through proxy: avoid buffering / stale Content-Length
  configure(proxy) {
    proxy.on("proxyRes", (proxyRes, req) => {
      const url = req.url ?? "";
      if (url.includes("/events")) {
        delete proxyRes.headers["content-length"];
        proxyRes.headers["cache-control"] = "no-cache, no-transform";
        proxyRes.headers["x-accel-buffering"] = "no";
      }
    });
  },
};
const streamingProxy = {
  ...apiProxy,
  rewrite: (p: string) => p,
};

export default defineConfig({
  base: "./",
  resolve: { alias: { "@ffmpeg/ffmpeg/dist/esm/index.js": "@ffmpeg/ffmpeg", "@ffmpeg/util/dist/esm/index.js": "@ffmpeg/util", "web-demuxer/dist/web-demuxer.js": "web-demuxer", "ffprobe-wasm/browser.mjs": "ffprobe-wasm", "@zip.js/zip.js/index.js": "@zip.js/zip.js", "@floating-ui/dom/dist/floating-ui.dom.browser.mjs": "@floating-ui/dom" } },
  worker: { format: "es" },
  build: { target: "esnext" },
  plugins: [omniclipComponent(), react()],
  optimizeDeps: { exclude: ["@omnimedia/omniclip", "@benev/construct"] },
  server: {
    port: 5173,
    allowedHosts,
    fs: {
      allow: [repoRoot],
    },
    proxy: {
      "/api": apiProxy,
      "/streaming": streamingProxy,
    },
  },
  preview: {
    port: 5173,
    allowedHosts,
    proxy: {
      "/api": apiProxy,
      "/streaming": streamingProxy,
    },
  },
});
