import { defineConfig } from 'vite';

export default defineConfig({
  build: { rollupOptions: { output: { manualChunks: { cytoscape: ['cytoscape'] } } } },
  server: {
    host: '127.0.0.1',
    proxy: { '/api': 'http://127.0.0.1:8765' },
  },
});
