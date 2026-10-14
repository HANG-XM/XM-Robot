import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vite";

// 渲染进程构建配置：源码在 renderer/，产物 renderer/dist
export default defineConfig({
  root: "renderer",
  plugins: [vue()],
  base: "./",
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
