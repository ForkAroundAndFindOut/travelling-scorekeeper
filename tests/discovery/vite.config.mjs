import { fileURLToPath } from "node:url"
import { resolve } from "node:path"
import { defineConfig } from "vite"

const here = fileURLToPath(new URL(".", import.meta.url))
const localModule = name => resolve(here, "node_modules", name)
export default defineConfig({
  resolve: {
    alias: {
      react: localModule("react"),
      "react-dom": localModule("react-dom"),
      "maplibre-gl": localModule("maplibre-gl"),
    },
  },
  esbuild: { jsx: "automatic" },
  server: {
    host: "127.0.0.1", port: 4183,
    fs: { allow: [resolve(here, "../.."), resolve(here, "node_modules")] },
    proxy: { "/api": "http://127.0.0.1:4184" },
  },
})
