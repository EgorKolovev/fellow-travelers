export interface Coordinates {
  lat: number;
  lon: number;
}

/** Принимаем только проверенную пару, в том числе из изолированной карты. */
export function coordinates(value: unknown): Coordinates | null {
  if (!value || typeof value !== 'object' || !('lat' in value) || !('lon' in value)) return null;
  const { lat, lon } = value;
  return typeof lat === 'number' &&
    Math.abs(lat) <= 90 &&
    typeof lon === 'number' &&
    Math.abs(lon) <= 180
    ? { lat, lon }
    : null;
}
