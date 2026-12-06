import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

const webRoot = fileURLToPath(new URL('.', import.meta.url));
const contractRoot = fileURLToPath(new URL('../../contracts/v1', import.meta.url));

export default defineConfig({
  esbuild: { jsx: 'automatic' },
  server: {
    host: process.env.SCOREKEEPER_WEB_HOST || '127.0.0.1',
    fs: { allow: [webRoot, contractRoot] },
    proxy: {
      '/api': {
        target: process.env.SCOREKEEPER_API_TARGET || 'http://127.0.0.1:8000',
        rewrite: path => path.replace(/^\/api(?=\/|$)/, ''),
      },
    },
  },
  preview: {
    host: '127.0.0.1',
  },
});
