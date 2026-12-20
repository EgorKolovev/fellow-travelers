import { fireEvent, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../api/errors';
import { EVENT_ID, makeEvent } from '../../test/events';
import { GDZ, MSK_LEN, SPB_MOS, SVO, makeTrainTrip, makeTrip } from '../../test/fixtures';
import { renderRoute } from '../../test/render';
import { TripForm } from './TripForm.tsx';

const api = vi.hoisted(() => ({
  fetchEvent: vi.fn(),
  fetchEventTrips: vi.fn(),
  createTrip: vi.fn(),
  updateTrip: vi.fn(),
  deleteTrip: vi.fn(),
  searchLocations: vi.fn(),
}));

vi.mock('../../api/events', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/events')>()),
  fetchEvent: api.fetchEvent,
}));
vi.mock('../../api/trips', () => ({
  fetchEventTrips: api.fetchEventTrips,
  createTrip: api.createTrip,
  updateTrip: api.updateTrip,
  deleteTrip: api.deleteTrip,
}));
vi.mock('../../api/locations', () => ({ searchLocations: api.searchLocations }));

const LIST = `/events/${EVENT_ID}/admin/trips`;
const trip = makeTrip();
const train = makeTrainTrip();

/** Как в App: `/trips/new` — отдельный маршрут без `:tripId`. */
function renderForm(path: string) {
  const route = path.endsWith('/new')
    ? '/events/:id/admin/trips/new'
    : '/events/:id/admin/trips/:tripId';
  return renderRoute(route, <TripForm />, path, [LIST]);
}

async function pickPoint(label: string, query: string, option: RegExp) {
  await userEvent.type(await screen.findByLabelText(label), query);
  await userEvent.click(await screen.findByRole('button', { name: option }));
}

describe('TripForm', () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset());
    api.fetchEvent.mockResolvedValue(makeEvent());
    api.fetchEventTrips.mockResolvedValue([trip, train]);
    api.searchLocations.mockImplementation(async (q: string, kind: string) => {
      if (kind === 'station') {
        return q.toLowerCase().startsWith('пит') ? [SPB_MOS] : [MSK_LEN];
      }
      return q.toLowerCase().startsWith('мос') ? [SVO] : [GDZ];
    });
  });

  it('создание: номер в верхнем регистре, проверка формата, тело запроса, назад к списку', async () => {
    api.createTrip.mockResolvedValue(trip);
    renderForm(`${LIST}/new`);

    const number = await screen.findByLabelText('Номер рейса');
    await userEvent.type(number, 'su-1148');
    expect(number).toHaveValue('SU-1148');
    await userEvent.click(screen.getByRole('button', { name: /Добавить рейс/ }));
    expect(number).toHaveAccessibleDescription(/Номер рейса — например, SU 1148/);
    expect(api.createTrip).not.toHaveBeenCalled();

    await userEvent.clear(number);
    await userEvent.type(number, 'su 1148');
    expect(number).toHaveValue('SU 1148');
    await pickPoint('Аэропорт вылета', 'мос', /Москва · SVO/);
    await pickPoint('Аэропорт прилёта', 'гел', /Геленджик · GDZ/);
    fireEvent.change(screen.getByLabelText('Вылет (местное время аэропорта вылета)'), {
      target: { value: '2026-08-22T08:40' },
    });
    fireEvent.change(screen.getByLabelText('Прилёт (местное время аэропорта прилёта)'), {
      target: { value: '2026-08-22T12:25' },
    });
    expect(screen.queryByLabelText(/Расчётное время прилёта/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Добавить рейс/ }));

    expect(api.createTrip).toHaveBeenCalledWith(EVENT_ID, {
      mode: 'flight',
      number: 'SU1148',
      departure_location_id: SVO.id,
      arrival_location_id: GDZ.id,
      scheduled_departure: '2026-08-22T08:40:00',
      scheduled_arrival: '2026-08-22T12:25:00',
    });
    expect(await screen.findByTestId('location')).toHaveTextContent(new RegExp(`^${LIST}$`));
  });

  it('«Рейсы и табло» в шапке возвращает к рейсам группы', async () => {
    renderForm(`${LIST}/new`);
    await screen.findByRole('heading', { name: 'Новый рейс' });
    await userEvent.click(screen.getByRole('button', { name: 'Рейсы и табло' }));
    expect(screen.getByTestId('location')).toHaveTextContent(new RegExp(`^${LIST}$`));
  });

  it('поезд: переключение сбрасывает точки, подписи и тело — по режиму', async () => {
    api.createTrip.mockResolvedValue(train);
    renderForm(`${LIST}/new`);

    // Выбрали аэропорт — при смене вида транспорта он больше не подходит.
    await pickPoint('Аэропорт вылета', 'мос', /Москва · SVO/);
    await userEvent.click(screen.getByRole('button', { name: 'Поезд' }));
    expect(screen.getByLabelText('Вокзал отправления')).toHaveValue('');

    expect(screen.getByLabelText('Номер поезда')).toBeInTheDocument();
    expect(screen.getByLabelText('Вокзал прибытия')).toBeInTheDocument();
    expect(
      screen.getByLabelText('Отправление (местное время вокзала отправления)'),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Прибытие (местное время вокзала прибытия)')).toBeInTheDocument();

    const number = screen.getByLabelText('Номер поезда');
    await userEvent.type(number, '001а');
    expect(number).toHaveValue('001А');
    await pickPoint('Вокзал отправления', 'мос', /Москва · MOW-LEN/);
    await pickPoint('Вокзал прибытия', 'пит', /Санкт-Петербург · SPB-MOS/);
    fireEvent.change(screen.getByLabelText('Отправление (местное время вокзала отправления)'), {
      target: { value: '2026-08-22T23:40' },
    });
    fireEvent.change(screen.getByLabelText('Прибытие (местное время вокзала прибытия)'), {
      target: { value: '2026-08-23T08:20' },
    });
    await userEvent.click(screen.getByRole('button', { name: /Добавить рейс/ }));

    expect(api.createTrip).toHaveBeenCalledWith(EVENT_ID, {
      mode: 'train',
      number: '001А',
      departure_location_id: MSK_LEN.id,
      arrival_location_id: SPB_MOS.id,
      scheduled_departure: '2026-08-22T23:40:00',
      scheduled_arrival: '2026-08-23T08:20:00',
    });
  });

  it('422 при создании — под полями', async () => {
    api.createTrip.mockRejectedValue(
      new ApiError(422, 'VALIDATION_ERROR', 'Проверьте введённые данные', {
        number: 'Такой рейс уже добавлен',
      }),
    );
    renderForm(`${LIST}/new`);
    await userEvent.type(await screen.findByLabelText('Номер рейса'), 'SU1148');
    await pickPoint('Аэропорт вылета', 'мос', /Москва · SVO/);
    await pickPoint('Аэропорт прилёта', 'гел', /Геленджик · GDZ/);
    fireEvent.change(screen.getByLabelText('Вылет (местное время аэропорта вылета)'), {
      target: { value: '2026-08-22T08:40' },
    });
    fireEvent.change(screen.getByLabelText('Прилёт (местное время аэропорта прилёта)'), {
      target: { value: '2026-08-22T12:25' },
    });
    await userEvent.click(screen.getByRole('button', { name: /Добавить рейс/ }));
    expect(await screen.findByLabelText('Номер рейса')).toHaveAccessibleDescription(
      /Такой рейс уже добавлен/,
    );
  });

  it('правка: предзаполнение, режим заблокирован, PATCH только изменений, назад к списку', async () => {
    api.updateTrip.mockResolvedValue(trip);
    renderForm(`${LIST}/${trip.id}`);

    expect(await screen.findByRole('heading', { name: 'Рейс SU 1148' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Самолёт' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Самолёт' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: 'Поезд' })).toBeDisabled();
    expect(screen.getByText(/Вид транспорта не меняется/)).toBeInTheDocument();
    expect(screen.getByLabelText('Номер рейса')).toHaveValue('SU 1148');
    expect(
      screen.getByRole('button', { name: /Аэропорт вылета: Москва · SVO/ }),
    ).toBeInTheDocument();
    const arrival = screen.getByLabelText('Прилёт (местное время аэропорта прилёта)');
    expect(arrival).toHaveValue('2026-08-22T12:25');

    fireEvent.change(arrival, { target: { value: '2026-08-22T12:50' } });
    fireEvent.change(screen.getByLabelText(/Расчётное время прилёта/), {
      target: { value: '2026-08-22T13:10' },
    });
    await userEvent.click(screen.getByRole('button', { name: /Сохранить/ }));

    expect(api.updateTrip).toHaveBeenCalledWith(trip.id, {
      scheduled_arrival: '2026-08-22T12:50:00',
      estimated_arrival: '2026-08-22T13:10:00',
    });
    expect(await screen.findByTestId('location')).toHaveTextContent(new RegExp(`^${LIST}$`));
  });

  it('правка поезда: вокзалы и подписи по режиму', async () => {
    api.updateTrip.mockResolvedValue(train);
    renderForm(`${LIST}/${train.id}`);

    expect(await screen.findByRole('heading', { name: 'Рейс 001А' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Поезд' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText('Номер поезда')).toHaveValue('001А');
    expect(
      screen.getByRole('button', { name: /Вокзал отправления: Москва · MOW-LEN/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Вокзал прибытия: Санкт-Петербург · SPB-MOS/ }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/Расчётное время прибытия/)).toBeInTheDocument();
  });

  it('рейса нет в списке — «Рейс не найден»', async () => {
    renderForm(`${LIST}/missing`);
    expect(await screen.findByText('Рейс не найден')).toBeInTheDocument();
  });

  it('удаление: подтверждение → DELETE → назад к списку', async () => {
    api.deleteTrip.mockResolvedValue(undefined);
    renderForm(`${LIST}/${trip.id}`);

    await userEvent.click(await screen.findByRole('button', { name: /Удалить рейс/ }));
    expect(screen.getByRole('heading', { name: 'Удалить рейс?' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Да, удалить' }));
    expect(api.deleteTrip).toHaveBeenCalledWith(trip.id);
    expect(await screen.findByTestId('location')).toHaveTextContent(new RegExp(`^${LIST}$`));
  });

  it('TRIP_IN_USE — объяснение на форме, остаёмся', async () => {
    api.deleteTrip.mockRejectedValue(
      new ApiError(409, 'TRIP_IN_USE', 'На рейс уже есть заявки — его нельзя удалить'),
    );
    renderForm(`${LIST}/${trip.id}`);

    await userEvent.click(await screen.findByRole('button', { name: /Удалить рейс/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Да, удалить' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'На этот рейс уже есть заявки — удалить нельзя. Исправьте данные рейса.',
    );
    expect(screen.getByLabelText('Номер рейса')).toBeInTheDocument();
    expect(screen.queryByTestId('location')).not.toBeInTheDocument();
  });
});
