/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { defineConfig, type Plugin } from 'vite';

// Как в nginx, у карты отдельный origin без доступа к API, исходникам и сессии Mini App.
const eventMap: Plugin = {
  name: 'event-map',
  configureServer(server) {
    const app = server.httpServer;
    if (!app || (server.config.mode !== 'e2e' && !server.config.env.VITE_YANDEX_MAPS_API_KEY))
      return;
    const csp = readFileSync(new URL('./nginx.conf', import.meta.url), 'utf8').match(
      /add_header Content-Security-Policy "([^"]+)"/,
    )?.[1];
    if (!csp) throw new Error('В nginx нет политики для карты');
    app.once('listening', () => {
      const address = app.address();
      if (!address || typeof address === 'string') return;
      const map = createServer((req, res) => {
        const path = req.url;
        if (path !== '/event-map.html' && path !== '/event-map.js') {
          res.writeHead(404).end();
          return;
        }
        const html = path.endsWith('.html');
        if (html) {
          res.setHeader(
            'Content-Security-Policy',
            csp.replace(
              '$forwarded_proto://$host:*',
              `http://localhost:${address.port} http://127.0.0.1:${address.port}`,
            ),
          );
          res.setHeader('Referrer-Policy', 'origin');
        }
        res.setHeader('Content-Type', html ? 'text/html' : 'text/javascript');
        res.end(readFileSync(new URL('./map' + path, import.meta.url)));
      });
      map.on('error', () => {
        server.config.logger.warn(`Не удалось запустить карту на порту ${address.port + 1}`);
      });
      map.listen(address.port + 1, address.address);
      app.once('close', () => map.close());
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
