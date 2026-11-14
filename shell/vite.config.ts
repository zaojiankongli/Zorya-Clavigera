import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
// @ts-expect-error type error without @types/node package
import process from "node:process";
const host = process.env.TAURI_DEV_HOST;

// https://vite.dev/config/
export default defineConfig(() => ({
  plugins: [vue()],
  clearScreen: false,
  build: {
    rollupOptions: {
      input: {
        main: "index.html",
        float: "float.html",
        overlay: "overlay.html",
        admin: "admin.html",
      },
      output: {
        // Name the on-demand Live2D chunk so the build output (and any gate that
        // asserts it is absent from the first-load HTML) can read it by name
        // instead of guessing which content-hashed chunk holds the framework.
        manualChunks(id: string) {
          return id.includes("vendor/cubism") ? "live2d" : undefined;
        },
      },
    },
  },
  server: {
    port: 1420,
    strictPort: true,
    host: host || false,
    hmr: host
      ? {
          protocol: "ws",
          host,
          port: 1421,
        }
      : undefined,
    watch: {
      ignored: ["**/src-tauri/**"],
    },
  },
}));
