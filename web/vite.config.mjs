import { defineConfig } from "vite";

export default defineConfig({
  build: {
    rollupOptions: {
      input: { workbench: "index.html", preview: "preview.html" },
    },
  },
});
