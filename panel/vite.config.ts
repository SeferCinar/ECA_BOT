import { svelte } from "@sveltejs/vite-plugin-svelte";
import { defineConfig } from "vitest/config";

const BOT = "http://127.0.0.1:8080"; // tools/panel_demo.py, or the bot itself

export default defineConfig(({ mode }) => ({
  plugins: [svelte()],
  // Otherwise the tests would get the parts of Svelte that are for servers.
  resolve: mode === "test" ? { conditions: ["browser"] } : {},
  build: {
    // Where the Python package has it. Its server knows "/" and "/assets/", nothing else.
    outDir: "../eca_bot/web/static",
    emptyOutDir: true,
    // Its content security policy refuses fonts and scripts in data: addresses.
    assetsInlineLimit: 0,
  },
  server: {
    proxy: {
      // The bot refuses what does not come from its own address.
      "/api": { target: BOT, changeOrigin: true, ws: true, headers: { Origin: BOT } },
    },
  },
  test: { include: ["src/**/*.test.ts"] },
}));
