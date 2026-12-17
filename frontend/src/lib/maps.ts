import type { Point } from '../api/types';

/**
 * Ссылка на точку во внешних картах (CAP-08, MVP): по координатам, если они заданы,
 * иначе поиском по адресу.
 */
export function yandexMapsUrl(point: Pick<Point, 'address' | 'lat' | 'lon'>): string {
  if (
    point.lat !== null &&
    point.lat !== undefined &&
    point.lon !== null &&
    point.lon !== undefined
  ) {
    return `https://yandex.ru/maps/?ll=${point.lon}%2C${point.lat}&pt=${point.lon}%2C${point.lat}&z=17&l=map`;
  }
  return `https://yandex.ru/maps/?text=${encodeURIComponent(point.address)}`;
}
