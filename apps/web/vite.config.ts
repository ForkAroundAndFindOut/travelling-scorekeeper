import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

const webRoot = fileURLToPath(new URL('.', import.meta.url));
const contractRoot = fileURLToPath(new URL('../../contracts/v1', import.meta.url));

const base = process.env.SCOREKEEPER_WEB_BASE || '/';
if (!/^\/(?:[a-zA-Z0-9_-]+\/)*$/.test(base)) {
  throw new Error('SCOREKEEPER_WEB_BASE must be an absolute path ending in a slash.');
}
const apiPrefix = base + 'api';

export default defineConfig({
  base,
  esbuild: { jsx: 'automatic' },
  server: {
    host: process.env.SCOREKEEPER_WEB_HOST || '127.0.0.1',
    fs: { allow: [webRoot, contractRoot] },
    proxy: {
      [apiPrefix]: {
        target: process.env.SCOREKEEPER_API_TARGET || 'http://127.0.0.1:8000',
        rewrite: path => path.slice(apiPrefix.length),
      },
    },
  },
  preview: {
    host: '127.0.0.1',
  },
});
