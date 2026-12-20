// Файл входит только в конфигурацию nginx внутри образа, вне каталога статики.
const key = process.env.VITE_YANDEX_MAPS_API_KEY?.trim() ?? '';
if (!/^[a-zA-Z0-9_-]{0,128}$/.test(key)) {
  throw new Error('Недопустимый формат VITE_YANDEX_MAPS_API_KEY');
}
process.stdout.write(`set $maps_key "${key}";\n`);
