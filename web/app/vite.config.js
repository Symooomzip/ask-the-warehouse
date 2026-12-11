import { defineConfig } from 'vite';

export default defineConfig({
  // GitHub Pages serves a project site from /<repo>/; set VITE_BASE for that build.
  base: process.env.VITE_BASE || '/',
  build: { rollupOptions: { input: { example: 'index.html', live: 'live.html' } } },
});
