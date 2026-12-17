import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { mergeConfig, type Plugin } from 'vite';
import config from './vite.config.ts';

// Эмулируем заголовок nginx именно для отдельного документа карты.
const mapPolicy: Plugin = {
  name: 'event-map-policy',
  configureServer(server) {
    const policy = readFileSync(new URL('./nginx.conf', import.meta.url), 'utf8').match(
      /add_header Content-Security-Policy "([^"]+)"/,
    )?.[1];
    if (!policy) throw new Error('В nginx нет политики для карты');
    server.middlewares.use('/event-map.html', (_req, res, next) => {
      res.setHeader('Content-Security-Policy', policy);
      next();
    });
  },
};

export default mergeConfig(config, {
  plugins: [mapPolicy],
  // Не читаем .env.local и .env.development.local обычной разработки.
  envDir: fileURLToPath(new URL('./.e2e', import.meta.url)),
  define: {
    'import.meta.env.VITE_YANDEX_MAPS_API_KEY': JSON.stringify('e2e-map-key'),
    'import.meta.env.VITE_API_BASE': JSON.stringify('/api/v1'),
    'import.meta.env.VITE_MOCK_API': JSON.stringify('false'),
    'import.meta.env.VITE_BOT_USERNAME': JSON.stringify('e2e_bot'),
  },
  server: {
    proxy: { '/api': 'http://127.0.0.1:18000' },
  },
});
