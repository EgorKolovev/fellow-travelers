import { expect, type Browser, type BrowserContext, type Page } from '@playwright/test';

export const BASE_URL = 'http://127.0.0.1:15173';

export type DevUser = 'admin' | 'maria' | 'anton';

export interface Session {
  context: BrowserContext;
  page: Page;
}

const DEV_USER_LABELS: Record<DevUser, string> = {
  admin: 'Иван Петров · +7 999 000-00-01',
  maria: 'Мария Соколова · +7 999 000-00-02',
  anton: 'Антон Максимов · +7 999 000-00-03',
};

const MSK_OFFSET_MS = 3 * 60 * 60 * 1000;
const MINUTE_MS = 60_000;

/** Отдельный контекст с выбранным dev-пользователем; выбор хранится в sessionStorage. */
export async function openAs(browser: Browser, user: DevUser): Promise<Session> {
  const context = await browser.newContext({
    baseURL: BASE_URL,
    locale: 'ru-RU',
    timezoneId: 'Europe/Moscow',
  });
  await context.addInitScript((label: string) => {
    try {
      sessionStorage.setItem('dev:user', label);
    } catch {
      // about:blank и прочие недоступные origins.
    }
  }, DEV_USER_LABELS[user]);
  try {
    const page = await context.newPage();
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Мои группы', exact: true })).toBeVisible();
    return { context, page };
  } catch (error) {
    await context.close();
    throw error;
  }
}

/** Москва — UTC+3 круглый год; возвращает локальное время для datetime-local. */
export function moscowDateTime(offsetMinutes: number): string {
  const shifted = new Date(Date.now() + offsetMinutes * MINUTE_MS + MSK_OFFSET_MS);
  return shifted.toISOString().slice(0, 16);
}

/** Локальная дата в Москве для input[type=date]. */
export function moscowDate(offsetDays = 0): string {
  return moscowDateTime(offsetDays * 24 * 60).slice(0, 10);
}

export function uniqueTitle(prefix: string): string {
  return `${prefix} ${Date.now()}`;
}

/** «SU100» → «SU 100»; уже разделённый номер остаётся как есть. */
export function formatFlightNumber(number: string): string {
  const compact = number.replace(/\s+/g, '').toUpperCase();
  const match = /^([A-Z0-9]{2,3}?)(\d{1,5}[A-Z]?)$/.exec(compact);
  return match ? `${match[1]} ${match[2]}` : number;
}

export function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Создание группы с «Моих групп»: заполняет форму и ждёт экран управления группой. */
export async function createEvent(
  page: Page,
  title: string,
  pick?: (page: Page) => Promise<void>,
): Promise<void> {
  await page.getByRole('button', { name: 'Создать группу', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Создать группу', exact: true })).toBeVisible();

  await page.getByLabel('Название', { exact: true }).fill(title);
  await page.getByLabel('Начало', { exact: true }).fill(moscowDate(-1));
  await page.getByLabel('Окончание', { exact: true }).fill(moscowDate(1));
  await page.getByLabel('Адрес', { exact: true }).fill('Отель «Космос»');
  if (pick) await pick(page);
  await page
    .getByLabel('Инструкция для участников', { exact: true })
    .fill('Встречаемся у стойки информации в терминале D');

  await page.getByRole('button', { name: 'Создать группу', exact: true }).click();
  await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible();
}

/** Добавление ручного рейса LED → SVO из хаба или с уже открытого экрана «Рейсы и табло». */
export async function addFlight(
  page: Page,
  options: { number: string; departureAt: string; arrivalAt: string },
): Promise<void> {
  const boardHeading = page.getByRole('heading', { name: 'Рейсы и табло', exact: true });
  if (!(await boardHeading.isVisible())) {
    await page.getByRole('button', { name: /Рейсы и табло/ }).click();
  }
  await expect(boardHeading).toBeVisible();
  const addButton = page.getByRole('button', { name: 'Добавить рейс', exact: true });
  await expect(addButton).toBeVisible();
  await addButton.click();
  await expect(page.getByRole('heading', { name: 'Новый рейс', exact: true })).toBeVisible();

  await page.getByLabel('Номер рейса', { exact: true }).fill(formatFlightNumber(options.number));
  await page.getByLabel('Аэропорт вылета', { exact: true }).fill('LED');
  await page.getByRole('button', { name: /Санкт-Петербург.*LED/ }).click();
  await page.getByLabel('Аэропорт прилёта', { exact: true }).fill('SVO');
  await page.getByRole('button', { name: /Москва.*SVO/ }).click();
  await page
    .getByLabel('Вылет (местное время аэропорта вылета)', { exact: true })
    .fill(options.departureAt);
  await page
    .getByLabel('Прилёт (местное время аэропорта прилёта)', { exact: true })
    .fill(options.arrivalAt);

  await page.getByRole('button', { name: 'Добавить рейс', exact: true }).click();
  await expect(boardHeading).toBeVisible();
  // В ответе API номер хранится компактно (SU100), а карточка табло подписана им же.
  await expect(
    page.getByRole('article', {
      name: `Рейс ${formatFlightNumber(options.number).replace(/\s+/g, '')}`,
    }),
  ).toBeVisible();
}

/** Возврат в хаб, переход в «Приглашение» и чтение шестизначного кода. */
export async function openInviteAndReadCode(page: Page): Promise<string> {
  await page.getByRole('button', { name: 'К управлению группой', exact: true }).click();
  await page
    .getByRole('button', { name: /Приглашение/ })
    .first()
    .click();
  await expect(page.getByRole('heading', { name: 'Приглашение', exact: true })).toBeVisible();

  const region = page.getByRole('region', { name: 'Код приглашения' });
  await expect(region).toBeVisible();
  const code = (await region.locator('p').first().textContent())?.trim() ?? '';
  expect(code).toMatch(/^[A-Z0-9]{6}$/);
  return code;
}

/** Вступление по коду с «Моих групп» и ожидание «Моей поездки» с кнопкой заявки. */
export async function joinByCode(page: Page, code: string, title: string): Promise<void> {
  await page.getByRole('button', { name: 'Ввести код приглашения', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Вступить в группу', exact: true })).toBeVisible();
  await page.getByLabel('Код приглашения', { exact: true }).fill(code);
  await page.getByRole('button', { name: 'Далее', exact: true }).click();
  await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Вступить', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Заполнить заявку', exact: true })).toBeVisible();
}

/** Мастер заявки на рейс SU 100: данные → рейс → один → ручная кладь → ожидание → подтверждение. */
export async function applyForFlight(
  page: Page,
  number: string,
  options?: { waitLabel?: string },
): Promise<void> {
  const waitLabel = options?.waitLabel ?? '15 минут';

  await page.getByRole('button', { name: 'Заполнить заявку', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Ваши данные', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Далее', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Откуда едете?', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Санкт-Петербург', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Выберите рейс', exact: true })).toBeVisible();
  await page.getByRole('button', { name: formatFlightNumber(number) }).click();
  await expect(page.getByRole('heading', { name: 'Летите с кем-то?', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Нет, лечу один', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Багаж', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Только ручная кладь' }).click();
  await expect(
    page.getByRole('heading', { name: 'Сколько готовы ждать попутчиков?', exact: true }),
  ).toBeVisible();
  await page.getByRole('button', { name: waitLabel, exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Всё верно?', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Да, всё верно', exact: true }).click();
  await expect(
    page.getByRole('heading', { name: 'С кем поедете на такси', exact: true }),
  ).toBeVisible();
}

/** «Обновить данные» на «Моей поездке» с ожиданием завершения запроса. */
export async function refreshMyTrip(page: Page): Promise<void> {
  const button = page.getByRole('button', { name: 'Обновить данные', exact: true });
  const response = page.waitForResponse((res) => {
    const url = new URL(res.url());
    return res.request().method() === 'GET' && url.pathname.endsWith('/my-trip');
  });
  await button.click();
  await response;
  await expect(button).toBeEnabled();
}

/** Проверяем ссылку в момент передачи из Mini App в Telegram, не открывая внешний сервис. */
export async function externalLink(page: Page, buttonName: string): Promise<URL> {
  await page.evaluate(() => {
    sessionStorage.removeItem('test:link');
    const proxy = (
      globalThis as unknown as {
        TelegramWebviewProxy: { postEvent: (name: string, body: string) => void };
      }
    ).TelegramWebviewProxy;
    const post = proxy.postEvent.bind(proxy);
    proxy.postEvent = (name, body) => {
      if (name === 'web_app_open_link') {
        sessionStorage.setItem('test:link', JSON.parse(body).url);
      } else post(name, body);
    };
  });
  await page.getByRole('button', { name: buttonName, exact: true }).click();
  const link = await page.evaluate(() => sessionStorage.getItem('test:link'));
  expect(link).toBeTruthy();
  return new URL(link!);
}

export function taxiLink(page: Page) {
  return externalLink(page, 'Заказать такси');
}
