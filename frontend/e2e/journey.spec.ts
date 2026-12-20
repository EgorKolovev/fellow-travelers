import { expect, test } from '@playwright/test';
import {
  addFlight,
  taxiLink,
  applyForFlight,
  createEvent,
  escapeRegExp,
  joinByCode,
  moscowDateTime,
  openAs,
  openInviteAndReadCode,
  refreshMyTrip,
  uniqueTitle,
  type Session,
} from './helpers';

test('основной путь: группа, подбор, контакты, такси и табло', async ({ browser }) => {
  const title = uniqueTitle('E2E поездка');
  const flight = {
    number: 'SU 100',
    departureAt: moscowDateTime(-180),
    arrivalAt: moscowDateTime(-30),
  };
  const sessions: Session[] = [];

  async function open(user: 'admin' | 'maria' | 'anton'): Promise<Session> {
    const session = await openAs(browser, user);
    sessions.push(session);
    return session;
  }

  try {
    const admin = await open('admin');
    const maria = await open('maria');
    const anton = await open('anton');
    let code = '';

    await test.step('Админ создаёт группу, рейс и приглашение', async () => {
      await createEvent(admin.page, title);
      await addFlight(admin.page, flight);
      code = await openInviteAndReadCode(admin.page);
    });

    await test.step('Мария вступает и подаёт заявку', async () => {
      await joinByCode(maria.page, code, title);
      await applyForFlight(maria.page, flight.number);
      await expect(
        maria.page.getByRole('heading', { name: 'С кем поедете на такси', exact: true }),
      ).toBeVisible();
      await expect(maria.page.getByText('Пока никого не нашли')).toBeVisible();
    });

    await test.step('Антон вступает и подаёт совместимую заявку', async () => {
      await joinByCode(anton.page, code, title);
      await applyForFlight(anton.page, flight.number);
      const fellows = anton.page.getByRole('list', { name: 'Попутчики' });
      await expect(fellows).toContainText('Мария Соколова');
      await expect(fellows).toContainText('+7 999 000 00 02');
    });

    await test.step('Мария обновляет экран и видит Антона и такси', async () => {
      await refreshMyTrip(maria.page);
      const fellows = maria.page.getByRole('list', { name: 'Попутчики' });
      await expect(fellows).toContainText('Антон Максимов');
      await expect(fellows).toContainText('+7 999 000 00 03');
      const maps = await taxiLink(maria.page);
      expect(maps.origin).toBe('https://yandex.ru');
      expect(maps.searchParams.get('text')).toBe('Отель «Космос»');
    });

    await test.step('Отметка «Я на месте» видна Антону', async () => {
      await maria.page.getByRole('button', { name: 'Я на месте', exact: true }).click();
      await expect(maria.page.getByText('Вы на месте')).toBeVisible();

      await refreshMyTrip(anton.page);
      const fellows = anton.page.getByRole('list', { name: 'Попутчики' });
      await expect(fellows).toContainText('На месте');
    });

    await test.step('Админ видит табло и трансфер', async () => {
      await admin.page.getByRole('button', { name: 'Управление группой', exact: true }).click();
      await expect(admin.page.getByRole('button', { name: /Приглашение/ }).first()).toBeVisible();
      await admin.page.getByRole('button', { name: 'Мои группы', exact: true }).click();
      await expect(
        admin.page.getByRole('heading', { name: 'Мои группы', exact: true }),
      ).toBeVisible();
      await admin.page.getByRole('button', { name: new RegExp(escapeRegExp(title)) }).click();
      await expect(admin.page.getByRole('heading', { name: title, exact: true })).toBeVisible();

      await expect(admin.page.getByRole('region', { name: 'Сводка' })).toContainText(
        'Ожидается 2 человека',
      );
      await expect(admin.page.getByRole('article', { name: 'Мария Соколова' })).toContainText(
        'На месте',
      );
      const antonCard = admin.page.getByRole('article', { name: 'Антон Максимов' });
      await expect(antonCard).toContainText('Попутчики найдены');
      await expect(antonCard).toContainText('Трансфер 1');

      await admin.page.getByRole('tab', { name: 'Трансферы', exact: true }).click();
      const transfers = admin.page.getByRole('list', { name: 'Трансферы' });
      await expect(transfers).toContainText('Трансфер 1 · 2 человека');
      await expect(transfers).toContainText('Мария');
      await expect(transfers).toContainText('Антон');
    });
  } finally {
    await Promise.all(sessions.map((session) => session.context.close()));
  }
});
