import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { HistoryEntry, HistoryPage } from '../../api/types';
import { EVENT_ID, makeEvent } from '../../test/events';
import { makeContact, makeTrip } from '../../test/fixtures';
import { renderRoute } from '../../test/render';
import { AdminHistory } from './AdminHistory';

const api = vi.hoisted(() => ({
  fetchEvent: vi.fn(),
  fetchAdminHistory: vi.fn(),
}));

vi.mock('../../api/events', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/events')>()),
  fetchEvent: api.fetchEvent,
}));
vi.mock('../../api/admin', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/admin')>()),
  fetchAdminHistory: api.fetchAdminHistory,
}));

const person = makeContact({ user_id: 'u1', first_name: 'Луна', last_name: 'Сокол' });

function entry(overrides: Partial<HistoryEntry> = {}): HistoryEntry {
  return {
    seq: 1,
    occurred_at: '2026-08-22T10:00:00+03:00',
    action: 'application_submitted',
    reason: null,
    actor_kind: 'participant',
    actor: person,
    subject: person,
    application_id: 'app-1',
    transfer_id: null,
    trip_id: makeTrip().id,
    details: { status: 'searching' },
    ...overrides,
  };
}

function renderHistory() {
  return renderRoute(
    '/events/:id/admin/history',
    <AdminHistory />,
    `/events/${EVENT_ID}/admin/history`,
    [`/events/${EVENT_ID}/admin`],
  );
}

describe('AdminHistory', () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset());
    api.fetchEvent.mockResolvedValue(makeEvent());
    const page: HistoryPage = { items: [entry()], next_before_seq: null };
    api.fetchAdminHistory.mockResolvedValue(page);
  });

  it('показывает записи с автором, деталями и временем', async () => {
    renderHistory();
    expect(await screen.findByText('Луна Сокол отправил заявку')).toBeInTheDocument();
    expect(screen.getByText('Статус: Ищем попутчиков')).toBeInTheDocument();
    expect(screen.getByText('Луна Сокол')).toBeInTheDocument();
    expect(screen.queryByText('Сервис', { exact: true })).not.toBeInTheDocument();
  });

  it('переводит действия и причины', async () => {
    api.fetchAdminHistory.mockResolvedValue({
      items: [
        entry({
          seq: 2,
          action: 'status_changed',
          actor_kind: 'participant',
          reason: 'go_solo',
          details: { from_status: 'searching', to_status: 'solo' },
        }),
        entry({
          seq: 3,
          action: 'transfer_created',
          actor_kind: 'system',
          actor: null,
          subject: null,
          reason: 'admin_edit',
          details: { application_ids: ['a', 'b'] },
        }),
      ],
      next_before_seq: null,
    } satisfies HistoryPage);
    renderHistory();
    expect(
      await screen.findByText('Луна Сокол: Ищем попутчиков → Еду самостоятельно'),
    ).toBeInTheDocument();
    expect(screen.getByText('Собран трансфер · 2')).toBeInTheDocument();
    expect(screen.getByText('Сервис')).toBeInTheDocument();
    expect(screen.getByText('правка организатора')).toBeInTheDocument();
  });

  it('отметки: «на месте» и «уехал» не путаются с отменой отъезда', async () => {
    api.fetchAdminHistory.mockResolvedValue({
      items: [
        entry({
          seq: 4,
          action: 'marks_changed',
          details: { at_meeting_point: true, departed: false },
        }),
        entry({
          seq: 5,
          action: 'marks_changed',
          details: { at_meeting_point: true, departed: true },
        }),
      ],
      next_before_seq: null,
    } satisfies HistoryPage);
    renderHistory();
    expect(await screen.findByText('Луна Сокол: на месте')).toBeInTheDocument();
    expect(screen.getByText('Луна Сокол: отмечен отъезд')).toBeInTheDocument();
    expect(screen.getAllByText('на месте · не уехал')).toHaveLength(1);
    expect(screen.getByText('на месте · уехал')).toBeInTheDocument();
    expect(screen.queryByText('отъезд отменён')).not.toBeInTheDocument();
  });

  it('подгружает следующую страницу по before_seq', async () => {
    api.fetchAdminHistory
      .mockResolvedValueOnce({ items: [entry({ seq: 2 })], next_before_seq: 2 })
      .mockResolvedValueOnce({ items: [entry({ seq: 1 })], next_before_seq: null });
    renderHistory();
    await userEvent.click(await screen.findByRole('button', { name: 'Показать ещё' }));
    await vi.waitFor(() =>
      expect(api.fetchAdminHistory).toHaveBeenLastCalledWith(EVENT_ID, {
        limit: 50,
        before_seq: 2,
      }),
    );
    expect(screen.getAllByText('Луна Сокол отправил заявку')).toHaveLength(2);
  });

  it('пусто — «Пока без изменений»', async () => {
    api.fetchAdminHistory.mockResolvedValue({ items: [], next_before_seq: null });
    renderHistory();
    expect(await screen.findByText('Пока без изменений')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Управление группой' }));
    expect(screen.getByTestId('location')).toHaveTextContent(`/events/${EVENT_ID}/admin`);
  });

  it('не админ — история не грузится', async () => {
    api.fetchEvent.mockResolvedValue(makeEvent({ is_admin: false, is_participant: true }));
    renderHistory();
    expect(
      await screen.findByText('Управлять группой может только организатор'),
    ).toBeInTheDocument();
    expect(api.fetchAdminHistory).not.toHaveBeenCalled();
  });
});
