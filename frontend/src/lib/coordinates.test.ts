import { describe, expect, it } from 'vitest';
import { coordinates } from './coordinates';

describe('coordinates', () => {
  it.each([
    null,
    {},
    { lat: 45 },
    { lon: 55 },
    { lat: '20', lon: 15 },
    { lat: NaN, lon: 0 },
    { lat: 91, lon: 0 },
    { lat: 0, lon: -181 },
  ])('отклоняет %j', (point) => {
    expect(coordinates(point)).toBeNull();
  });
  it('оставляет только валидные координаты, включая ноль', () => {
    expect(coordinates({ lat: 0, lon: 180, extra: true })).toEqual({ lat: 0, lon: 180 });
  });
});
