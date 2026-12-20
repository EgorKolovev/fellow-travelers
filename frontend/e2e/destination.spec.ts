import { expect, test } from '@playwright/test';
import {
  addFlight,
  taxiLink,
  applyForFlight,
  createEvent,
  externalLink,
  joinByCode,
  moscowDateTime,
  openAs,
  openInviteAndReadCode,
  uniqueTitle,
} from './helpers';

test('при отказе Яндекса доступны внешний поиск и сохранение адреса', async ({ browser }) => {
  const { page, context } = await openAs(browser, 'admin');
  try {
    let requests = 0;
    await page.route('**/event-map-sdk', async (route) => {
      requests++;
      await route.fulfill({ status: 403, contentType: 'application/json', body: '{}' });
    });
    await createEvent(page, uniqueTitle('Без метки'), async () => {
      expect(requests).toBe(0);
      await page.getByRole('button', { name: 'Указать на карте' }).click();
      await expect(page.getByRole('alert')).toContainText('карта недоступна');
      expect(requests).toBe(1);
      const url = await externalLink(page, 'Открыть в Яндекс Картах');
      expect(url.origin + url.pathname).toBe('https://yandex.ru/maps/');
      expect(url.searchParams.get('text')).toBe('Отель «Космос»');
      await page.getByRole('button', { name: 'Отмена', exact: true }).click();
      await expect(page.getByRole('dialog')).toHaveCount(0);
    });
    await page.getByRole('button', { name: /Настройки группы/ }).click();
    await expect(page.getByLabel('Адрес', { exact: true })).toHaveValue('Отель «Космос»');
    await expect(page.getByText('Точка указана')).toHaveCount(0);
    expect(requests).toBe(1);
  } finally {
    await context.close();
  }
});

// Подменяется только внешний SDK. Настоящий iframe, адаптер и обмен сообщениями сохраняются.
const sdk = `
  window.ymaps3 = {
    ready: Promise.resolve(),
    YMap: class {
      constructor(el, {location}) {
        el.dataset.center = location.center.join(',');
        try {
          void window.parent.document;
        } catch (error) {
          el.dataset.parentAccess = error.name;
        }
        try {
          void window.sessionStorage;
        } catch (error) {
          el.dataset.storageAccess = error.name;
        }
        this.el = el;
      }
      addChild(child) {
        if (child.onClick) this.el.onclick = () => child.onClick(null, {coordinates: [37.64,55.82]});
        if (child.pin) this.el.append(child.pin);
      }
    },
    YMapDefaultSchemeLayer: class {},
    YMapDefaultFeaturesLayer: class {},
    YMapMarker: class {constructor(_, pin) {this.pin = pin} update() {}},
    YMapListener: class {constructor({onClick}) {this.onClick = onClick}}
  };
`;

test('метка сохраняется, а такси получает только пункт назначения', async ({ browser }) => {
  const title = uniqueTitle('Метка');
  const admin = await openAs(browser, 'admin');
  const rider = await openAs(browser, 'maria');
  try {
    const { page } = admin;
    await page.setViewportSize({ width: 390, height: 844 });
    const requests: Record<string, string>[] = [];
    await page.route('**/event-map-sdk', async (route) => {
      requests.push(await route.request().allHeaders());
      await route.fulfill({ contentType: 'application/javascript', body: sdk });
    });
    const map = page.frameLocator('iframe[title="Яндекс Карты"]').locator('#map');
    await createEvent(page, title, async () => {
      await page.getByRole('button', { name: 'Указать на карте' }).click();
      await expect(map).toHaveAttribute('data-center', '60.6,56.84');
      const src = await page.getByTitle('Яндекс Карты').getAttribute('src');
      expect(src).toBe('/event-map.html');
      expect(requests).toHaveLength(1);
      expect(requests[0].referer).toBe(new URL(page.url()).origin + '/');
      expect(requests[0]['x-maps-key']).toBeUndefined();
      expect(requests[0].authorization).toBeUndefined();
      expect(requests[0].cookie).toBeUndefined();
      await expect(map).toHaveAttribute('data-parent-access', 'SecurityError');
      await expect(map).toHaveAttribute('data-storage-access', 'SecurityError');
      await map.click();
      await page.getByRole('button', { name: 'Подтвердить' }).click();
      await expect(page.getByRole('dialog')).toHaveCount(0);
      await expect(page.getByText('Точка указана')).toBeVisible();
    });
    await page.getByRole('button', { name: /Настройки группы/ }).click();
    await page.getByRole('button', { name: 'Изменить на карте' }).click();
    await expect(map).toHaveAttribute('data-center', '37.64,55.82');
    expect(requests).toHaveLength(2);
    await page.evaluate(() => {
      const bridge = globalThis as unknown as {
        Telegram: { WebView: { receiveEvent(name: string): void } };
      };
      bridge.Telegram.WebView.receiveEvent('back_button_pressed');
    });
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.getByLabel('Адрес', { exact: true })).toHaveValue('Отель «Космос»');
    await expect(page.getByText('Точка указана')).toBeVisible();
    await page.getByRole('button', { name: 'Сохранить' }).click();
    await addFlight(page, {
      number: 'SU 112',
      departureAt: moscowDateTime(-150),
      arrivalAt: moscowDateTime(-15),
    });
    const code = await openInviteAndReadCode(page);
    await joinByCode(rider.page, code, title);
    await applyForFlight(rider.page, 'SU 112');
    const url = await taxiLink(rider.page);
    expect(url.origin).toBe('https://3.redirect.appmetrica.yandex.com');
    expect(Object.fromEntries(url.searchParams)).toEqual({
      'end-lat': '55.82',
      'end-lon': '37.64',
      ref: 'fellowtravelers',
      appmetrica_tracking_id: 'e2e-tracking-id',
    });
  } finally {
    await Promise.all([admin.context.close(), rider.context.close()]);
  }
});
