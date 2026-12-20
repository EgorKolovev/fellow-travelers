import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../api/errors';
import type { Board } from '../../api/types';
import { EVENT_ID, makeEvent } from '../../test/events';
import { SPB_MOS, makeTrainTrip, makeTrip } from '../../test/fixtures';
import { renderRoute } from '../../test/render';
import { Trips } from './Trips';

const api = vi.hoisted(() => ({
  fetchEvent: vi.fn(),
  fetchAdminBoard: vi.fn(),
}));

vi.mock('../../api/events', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/events')>()),
  fetchEvent: api.fetchEvent,
}));
vi.mock('../../api/admin', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/admin')>()),
  fetchAdminBoard: api.fetchAdminBoard,
}));

const TRIP = makeTrip({ id: 'trip-1', number: 'SU1148' });
const TRIP_2 = makeTrip({
  id: 'trip-2',
  number: 'U6219',
  scheduled_departure: '2026-08-23T06:00:00+05:00',
  arrival_location: {
    ...makeTrip().arrival_location,
    id: 'loc-2',
    city: 'Сочи',
    code: 'AER',
  },
});
const TRAIN = makeTrainTrip({ id: 'trip-train', arrival_location: SPB_MOS });

const BOARD: Board = {
  counters: {
    expected: 2,
    searching: 0,
    assigned: 2,
    solo: 0,
    at_meeting_point: 1,
    departed: 0,
  },
  trips: [
    { trip: TRIP, people: 2, application_ids: ['app-1'] },
    { trip: TRIP_2, people: 0, application_ids: [] },
    { trip: TRAIN, people: 0, application_ids: [] },
  ],
};

const BASE = `/events/${EVENT_ID}/admin/trips`;

function renderTrips(search = '') {
  return renderRoute('/events/:id/admin/trips', <Trips />, `${BASE}${search}`, [
    `/events/${EVENT_ID}/admin`,
  ]);
}

describe('Trips (Рейсы и табло)', () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset());
    api.fetchEvent.mockResolvedValue(makeEvent());
    api.fetchAdminBoard.mockResolvedValue(BOARD);
  });

  it('«Добавить рейс» первая, затем фильтры и рейсы с количеством людей', async () => {
    renderTrips();
    const add = await screen.findByRole('button', { name: /Добавить рейс/ });
    const filters = screen.getByRole('group', { name: 'Статус рейса' });
    expect(add.compareDocumentPosition(filters) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    const list = await screen.findByRole('list', { name: 'Рейсы группы' });
    const cards = within(list).getAllByRole('article');
    expect(cards[0]).toHaveAttribute('aria-label', 'Рейс SU1148');
    expect(cards[0]).toHaveTextContent('Участники рейса · 2 человека');
    expect(
      within(cards[1]!).queryByRole('button', { name: /Участники рейса/ }),
    ).not.toBeInTheDocument();
    // Имён участников на объединённом экране нет.
    expect(screen.queryByText('Луна Сокол')).not.toBeInTheDocument();
    // Сводных счётчиков тоже нет.
    expect(screen.queryByRole('region', { name: 'Сводка' })).not.toBeInTheDocument();
  });

  it('«Добавить рейс» → форма нового рейса', async () => {
    renderTrips();
    await userEvent.click(await screen.findByRole('button', { name: /Добавить рейс/ }));
    expect(screen.getByTestId('location')).toHaveTextContent(`${BASE}/new`);
  });

  it('клик по карандашу → редактирование рейса', async () => {
    renderTrips();
    const cards = await screen.findAllByRole('article', { name: /Рейс/ });
    await userEvent.click(within(cards[0]!).getByRole('button', { name: 'Изменить рейс' }));
    expect(screen.getByTestId('location')).toHaveTextContent(`${BASE}/trip-1`);
  });

  it('фильтр статуса — на клиенте, параметр в URL', async () => {
    const { router } = renderTrips();
    await screen.findByRole('list', { name: 'Рейсы группы' });
    await userEvent.click(screen.getByRole('button', { name: 'Задержаны' }));
    expect(router.state.location.search).toBe('?status=delayed');
    expect(await screen.findByText('Рейсов не нашли')).toBeInTheDocument();
    expect(api.fetchAdminBoard).toHaveBeenCalledTimes(1);
  });

  it('фильтр точки прибытия — на клиенте; фильтры из URL переживают ремоунт', async () => {
    const first = renderTrips('?arrival=loc-2');
    expect(await screen.findByRole('combobox', { name: 'Точка прибытия' })).toHaveValue('loc-2');
    expect(screen.getByRole('article', { name: 'Рейс U6219' })).toBeInTheDocument();
    expect(screen.queryByRole('article', { name: 'Рейс SU1148' })).not.toBeInTheDocument();
    first.unmount();

    renderTrips('?status=scheduled&arrival=loc-2');
    expect(await screen.findByRole('button', { name: 'По расписанию' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(screen.getByRole('combobox', { name: 'Точка прибытия' })).toHaveValue('loc-2');
  });

  it('вокзал в фильтре: «Санкт-Петербург · SPB-MOS» и поезд на табло', async () => {
    const { router } = renderTrips();
    const select = await screen.findByRole('combobox', { name: 'Точка прибытия' });
    expect(
      within(select).getByRole('option', { name: 'Санкт-Петербург · SPB-MOS' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('article', { name: 'Рейс 001А' })).toBeInTheDocument();
    await userEvent.selectOptions(select, SPB_MOS.id);
    expect(router.state.location.search).toBe(`?arrival=${SPB_MOS.id}`);
    expect(screen.getByRole('article', { name: 'Рейс 001А' })).toBeInTheDocument();
    expect(screen.queryByRole('article', { name: 'Рейс SU1148' })).not.toBeInTheDocument();
  });

  it('«Участники рейса» ведёт на фильтр по рейсу', async () => {
    renderTrips();
    const cards = await screen.findAllByRole('article', { name: /Рейс/ });
    await userEvent.click(within(cards[0]!).getByRole('button', { name: /Участники рейса/ }));
    expect(screen.getByTestId('location')).toHaveTextContent(
      `/events/${EVENT_ID}/admin?tab=participants&trip=trip-1`,
    );
  });

  it('пусто с фильтром — «Рейсов не нашли»', async () => {
    api.fetchAdminBoard.mockResolvedValue({
      counters: BOARD.counters,
      trips: [],
    });
    renderTrips('?status=cancelled');
    expect(await screen.findByText('Рейсов не нашли')).toBeInTheDocument();
  });

  it('пусто без фильтров — «Рейсов пока нет»', async () => {
    api.fetchAdminBoard.mockResolvedValue({ counters: BOARD.counters, trips: [] });
    renderTrips();
    expect(await screen.findByText('Рейсов пока нет')).toBeInTheDocument();
    expect(screen.getByText('Добавьте рейсы, которыми едут участники')).toBeInTheDocument();
  });

  it('«Управление группой» в шапке возвращает назад; большой кнопки нет', async () => {
    renderTrips();
    await screen.findByRole('list', { name: 'Рейсы группы' });
    expect(screen.queryByRole('button', { name: /К управлению группой/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Управление группой' }));
    expect(screen.getByTestId('location')).toHaveTextContent(`/events/${EVENT_ID}/admin`);
  });

  it('ошибка — экран с повтором', async () => {
    api.fetchAdminBoard.mockRejectedValueOnce(
      new ApiError(500, 'INTERNAL_ERROR', 'Сервер недоступен'),
    );
    renderTrips();
    expect(await screen.findByText('Сервер недоступен')).toBeInTheDocument();
  });

  it('не админ — «только организатор», табло не грузится', async () => {
    api.fetchEvent.mockResolvedValue(makeEvent({ is_admin: false, is_participant: true }));
    renderTrips();
    expect(
      await screen.findByText('Управлять группой может только организатор'),
    ).toBeInTheDocument();
    expect(api.fetchAdminBoard).not.toHaveBeenCalled();
  });
});
