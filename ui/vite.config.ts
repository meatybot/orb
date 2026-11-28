// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// `npm run dev` serves the UI on :5173 and proxies /api to a local orb server.
const target = process.env.ORB_API ?? "http://127.0.0.1:8740";

export default defineConfig({
  plugins: [svelte()],
  build: { outDir: "dist", emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: {
    proxy: { "/api": { target, ws: true, changeOrigin: true } },
  },
});
