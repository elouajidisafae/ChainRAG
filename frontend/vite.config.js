import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'CHAINRAG_');
  const proxy = {
    '/api': {
      target: env.CHAINRAG_BACKEND_URL || 'http://127.0.0.1:8002',
      rewrite: (path) => path.replace(/^\/api(?=\/|$)/, ''),
      proxyTimeout: 620_000,
    },
  };

  return { plugins: [react()], server: { proxy }, preview: { proxy } };
});
