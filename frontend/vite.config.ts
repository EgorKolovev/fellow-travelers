/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react';
import { readFileSync } from 'node:fs';
import { defineConfig, type Plugin } from 'vite';

// Те же пути и ограничения, что в nginx. Сам SDK исполняется только внутри sandbox.
const eventMap: Plugin = {
  name: 'event-map',
  configureServer(server) {
    const csp = readFileSync(new URL('./nginx.conf', import.meta.url), 'utf8').match(
      /add_header Content-Security-Policy "(default-src 'none'; script-src [^"]+)"/,
    )?.[1];
    if (!csp) throw new Error('В nginx нет политики для карты');
    server.middlewares.use(async (req, res, next) => {
      if (req.url === '/event-map.html') {
        res.setHeader('Content-Security-Policy', csp);
        res.setHeader('Referrer-Policy', 'origin');
      }
      if (req.url !== '/event-map-sdk') return next();
      const key = server.config.env.VITE_YANDEX_MAPS_API_KEY?.trim();
      const referer = req.headers.referer;
      const scheme = server.config.server.https ? 'https' : 'http';
      if (
        req.method !== 'GET' ||
        referer !== `${scheme}://${req.headers.host}/` ||
        !key ||
        server.config.mode === 'e2e' ||
        !/^[a-zA-Z0-9_-]{1,128}$/.test(key)
      ) {
        res.writeHead(403).end();
        return;
      }
      res.setHeader('Cache-Control', 'no-store');
      try {
        const response = await fetch(
          'https://api-maps.yandex.ru/v3/?' + new URLSearchParams({ apikey: key, lang: 'ru_RU' }),
          {
            headers: { Referer: referer },
            redirect: 'error',
            signal: AbortSignal.timeout(10000),
          },
        );
        const body = Buffer.from(await response.arrayBuffer());
        res.setHeader('Content-Type', response.headers.get('content-type') ?? 'text/plain');
        res.writeHead(response.status).end(body);
      } catch {
        res.writeHead(502).end();
      }
    });
  },
};

export default defineConfig({
  plugins: [react(), eventMap],
  server: {
    // Cloudflare quick tunnel: адрес меняется при каждом запуске, разрешаем весь домен
    allowedHosts: ['.trycloudflare.com'],
    proxy: {
      '/api': 'http://localhost:8000',
    },
  },
  test: {
    include: ['src/**/*.test.{ts,tsx}'],
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    css: { modules: { classNameStrategy: 'non-scoped' } },
  },
});
