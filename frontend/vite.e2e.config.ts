import { fileURLToPath } from 'node:url';
import { mergeConfig } from 'vite';
import config from './vite.config.ts';

export default mergeConfig(config, {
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
