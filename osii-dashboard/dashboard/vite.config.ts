// vite.config.ts
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { svelte } from "@sveltejs/vite-plugin-svelte";

const apiPort = process.env.OSII_API_PORT ?? "8511";
const chatPort = process.env.OSII_CHAT_PORT ?? "8611";

export default defineConfig({
  plugins: [react(), svelte()],
  server: {
    port: 5173,
    proxy: {
      // The desktop chooser checks that the browser's Origin matches Host.
      "^/api/browse/choose-(folder|files)$": { target: `http://127.0.0.1:${apiPort}`, changeOrigin: false },
      "/api": `http://127.0.0.1:${apiPort}`,
      "/artifact": `http://127.0.0.1:${apiPort}`,
      "/chat-api": {
        target: `http://127.0.0.1:${chatPort}`,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/chat-api/, "/api"),
      },
    },
  },
});
