import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import { cwd } from 'node:process';

function sendProxyUnavailable(res) {
  if (!res) {
    return;
  }

  if (typeof res.writeHead !== 'function' || typeof res.end !== 'function') {
    if (!res.destroyed && typeof res.destroy === 'function') {
      res.destroy();
    }
    return;
  }

  if (res.headersSent || res.writableEnded || res.destroyed) {
    return;
  }

  res.writeHead(502, { 'Content-Type': 'application/json' });
  res.end(JSON.stringify({ detail: 'API proxy target is unavailable' }));
}

function createApiProxy(target) {
  return {
    target,
    changeOrigin: true,
    ws: true,
    configure(proxy) {
      proxy.on('error', (_err, _req, res) => {
        sendProxyUnavailable(res);
      });
    }
  };
}

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, cwd(), '');
  const apiProxyTarget = env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000';

  return {
    plugins: [react()],
    build: {
      emptyOutDir: true,
      chunkSizeWarningLimit: 600,
      rollupOptions: {
        output: {
          manualChunks(id) {
            if (!id.includes('node_modules')) {
              return undefined;
            }

            if (id.includes('three')) {
              return 'vendor-three';
            }
            if (id.includes('gsap')) {
              return 'vendor-gsap';
            }
            if (id.includes('hls.js')) {
              return 'vendor-hls';
            }
            if (id.includes('lucide-react')) {
              return 'vendor-icons';
            }
            if (id.includes('react')) {
              return 'vendor-react';
            }
            return 'vendor';
          }
        }
      }
    },
    server: {
      proxy: {
        '/api': createApiProxy(apiProxyTarget),
        '/ws': createApiProxy(apiProxyTarget)
      }
    }
  };
});
