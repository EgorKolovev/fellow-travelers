import { expect, test } from '@playwright/test';
import {
  addFlight,
  applyForFlight,
  createEvent,
  joinByCode,
  moscowDateTime,
  openAs,
  openInviteAndReadCode,
  refreshMyTrip,
  uniqueTitle,
  type Session,
} from './helpers';

test('worker пересчитывает тройку после задержки рейса', async ({ browser }) => {
  const title = uniqueTitle('E2E задержка');
  const departureAt = moscowDateTime(-240);
  const earlyFlight = {
    number: 'SU 100',
    departureAt,
    arrivalAt: moscowDateTime(-90),
  };
  const lateFlight = {
    number: 'SU 300',
    departureAt,
    arrivalAt: moscowDateTime(-80),
  };
  const delayedArrival = moscowDateTime(-60);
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

    await test.step('Админ создаёт группу, два рейса и приглашение', async () => {
      await createEvent(admin.page, title);
      await addFlight(admin.page, earlyFlight);
      await addFlight(admin.page, lateFlight);
      code = await openInviteAndReadCode(admin.page);
      await admin.page.getByRole('button', { name: 'Управление группой', exact: true }).click();
      await expect(admin.page.getByRole('heading', { name: title, exact: true })).toBeVisible();
    });

    await test.step('Собирается пара Мария + Антон и тройка с админом', async () => {
      await joinByCode(maria.page, code, title);
      await applyForFlight(maria.page, earlyFlight.number);
      await joinByCode(anton.page, code, title);
      await applyForFlight(anton.page, earlyFlight.number);
      await expect(anton.page.getByRole('list', { name: 'Попутчики' })).toContainText(
        'Мария Соколова',
      );

      await admin.page.getByRole('button', { name: 'Вступить как участник', exact: true }).click();
      await expect(
        admin.page.getByRole('button', { name: 'Заполнить заявку', exact: true }),
      ).toBeVisible();
      await applyForFlight(admin.page, lateFlight.number, { waitLabel: 'Не хочу ждать' });
      const adminFellows = admin.page.getByRole('list', { name: 'Попутчики' });
      await expect(adminFellows).toContainText('Мария Соколова');
      await expect(adminFellows).toContainText('Антон Максимов');
    });

    await test.step('Админ переносит поздний рейс', async () => {
      await admin.page.getByRole('button', { name: /Управление группой/ }).click();
      await expect(admin.page.getByRole('heading', { name: title, exact: true })).toBeVisible();
      await admin.page.getByRole('button', { name: /Рейсы и табло/ }).click();
      await expect(
        admin.page.getByRole('heading', { name: 'Рейсы и табло', exact: true }),
      ).toBeVisible();

      const lateCard = admin.page.getByRole('article', { name: 'Рейс SU300' });
      await expect(lateCard).toBeVisible();
      await lateCard.getByRole('button', { name: 'Изменить рейс', exact: true }).click();
      await expect(
        admin.page.getByRole('heading', { name: 'Рейс SU 300', exact: true }),
      ).toBeVisible();
      await admin.page
        .getByLabel('Расчётное время прилёта (если рейс задерживается)', { exact: true })
        .fill(delayedArrival);
      await admin.page.getByRole('button', { name: 'Сохранить', exact: true }).click();
      await expect(
        admin.page.getByRole('heading', { name: 'Рейсы и табло', exact: true }),
      ).toBeVisible();
    });

    await test.step('Worker исключает Ивана из тройки', async () => {
      await admin.page.getByRole('button', { name: 'Управление группой', exact: true }).click();
      await admin.page.getByRole('button', { name: /Моя поездка/ }).click();

      const refreshButton = admin.page.getByRole('button', {
        name: 'Обновить данные',
        exact: true,
      });
      const emptyTitle = admin.page.getByRole('heading', { name: 'Пока никого не нашли' });

      await expect(async () => {
        if ((await refreshButton.isVisible()) && (await refreshButton.isEnabled())) {
          await refreshButton.click();
          await expect(refreshButton).toBeEnabled({ timeout: 2_000 });
        }
        await expect(emptyTitle).toBeVisible({ timeout: 1_500 });
      }).toPass({ timeout: 15_000 });
    });

    await test.step('Пара Мария + Антон осталась вместе', async () => {
      await refreshMyTrip(maria.page);
      const fellows = maria.page.getByRole('list', { name: 'Попутчики' });
      await expect(fellows).toContainText('Антон Максимов');
      await expect(fellows).not.toContainText('Иван Петров');
    });
  } finally {
    await Promise.all(sessions.map((session) => session.context.close()));
  }
});
