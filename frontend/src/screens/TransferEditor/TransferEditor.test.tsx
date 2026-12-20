import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AdminParticipant, Transfer } from '../../api/types';
import { EVENT_ID, makeEvent } from '../../test/events';
import { makeContact, makeTrip } from '../../test/fixtures';
import { makeApplication, makeMember, makeTransfer } from '../../test/myTrip';
import { renderRoute } from '../../test/render';
import { TransferEditor } from './TransferEditor';

const api = vi.hoisted(() => ({
  fetchEvent: vi.fn(),
  fetchAdminParticipants: vi.fn(),
  fetchAdminTransfers: vi.fn(),
  createAdminTransfer: vi.fn(),
  setAdminTransferMembers: vi.fn(),
}));

vi.mock('../../api/events', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/events')>()),
  fetchEvent: api.fetchEvent,
}));
vi.mock('../../api/admin', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/admin')>()),
  fetchAdminParticipants: api.fetchAdminParticipants,
  fetchAdminTransfers: api.fetchAdminTransfers,
  createAdminTransfer: api.createAdminTransfer,
  setAdminTransferMembers: api.setAdminTransferMembers,
}));

const TRIP = makeTrip();
const A = makeApplication({
  id: 'app-a',
  trip: TRIP,
  passengers: 1,
  baggage_count: 0,
});
const B = makeApplication({
  id: 'app-b',
  trip: { ...TRIP, id: 'trip-b', number: 'SU1150' },
  passengers: 1,
  baggage_count: 1,
});

function participant(app: typeof A, name: string): AdminParticipant {
  return {
    contact: makeContact({ user_id: `u-${app.id}`, first_name: name, last_name: null }),
    application: app,
  };
}

const COUNTERS = {
  expected: 2,
  searching: 2,
  assigned: 0,
  solo: 0,
  at_meeting_point: 0,
  departed: 0,
};

function renderEditor(
  path = `/events/${EVENT_ID}/admin/transfers/new`,
  route = '/events/:id/admin/transfers/new',
) {
  return renderRoute(route, <TransferEditor />, path);
}

describe('TransferEditor', () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset());
    api.fetchEvent.mockResolvedValue(makeEvent());
    api.fetchAdminTransfers.mockResolvedValue([]);
    api.fetchAdminParticipants.mockResolvedValue({
      counters: COUNTERS,
      participants: [participant(A, 'Анна'), participant(B, 'Борис')],
    });
    api.createAdminTransfer.mockResolvedValue(makeTransfer({ id: 'new-transfer' }));
    api.setAdminTransferMembers.mockResolvedValue(makeTransfer());
  });

  it('собирает трансфер из двух заявок', async () => {
    const { router } = renderEditor();
    expect(await screen.findByRole('heading', { name: 'Новый трансфер' })).toBeInTheDocument();
    const create = screen.getByRole('button', { name: 'Собрать трансфер' });
    expect(create).toBeDisabled();

    await userEvent.click(screen.getByRole('checkbox', { name: /Анна/ }));
    await userEvent.click(screen.getByRole('checkbox', { name: /Борис/ }));
    expect(create).toBeEnabled();
    expect(screen.getByText(/2 заявки · 2 из 3 мест · багаж 1 из 2/)).toBeInTheDocument();

    await userEvent.click(create);
    expect(api.createAdminTransfer).toHaveBeenCalledWith(EVENT_ID, ['app-a', 'app-b']);
    await vi.waitFor(() =>
      expect(router.state.location.pathname).toBe(
        `/events/${EVENT_ID}/admin/transfers/new-transfer`,
      ),
    );
  });

  it('«Управление группой» возвращает к списку трансферов', async () => {
    renderEditor();
    await screen.findByRole('heading', { name: 'Новый трансфер' });
    await userEvent.click(screen.getByRole('button', { name: 'Управление группой' }));
    expect(screen.getByTestId('location')).toHaveTextContent(
      `/events/${EVENT_ID}/admin?tab=transfers`,
    );
  });

  it('не даёт превысить вместимость машины', async () => {
    const heavy = { ...A, passengers: 2 as const, baggage_count: 2 };
    api.fetchAdminParticipants.mockResolvedValue({
      counters: COUNTERS,
      participants: [participant(heavy, 'Анна'), participant(B, 'Борис')],
    });
    renderEditor();
    await userEvent.click(await screen.findByRole('checkbox', { name: /Анна/ }));
    expect(screen.getByRole('checkbox', { name: /Борис/ })).toBeDisabled();
  });

  it('правит состав существующего трансфера', async () => {
    const transfer: Transfer = makeTransfer({
      id: 't-1',
      passengers_total: 1,
      baggage_total: 0,
      members: [makeMember({ application_id: 'app-a', contact: participant(A, 'Анна').contact })],
    });
    api.fetchAdminTransfers.mockResolvedValue([transfer]);
    const { router } = renderEditor(
      `/events/${EVENT_ID}/admin/transfers/t-1/edit`,
      '/events/:id/admin/transfers/:tid/edit',
    );
    expect(await screen.findByRole('heading', { name: 'Трансфер 1' })).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /Анна/ })).toBeChecked();
    await userEvent.click(screen.getByRole('checkbox', { name: /Борис/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Сохранить состав' }));
    expect(api.setAdminTransferMembers).toHaveBeenCalledWith(EVENT_ID, 't-1', ['app-a', 'app-b']);
    await vi.waitFor(() =>
      expect(router.state.location.pathname).toBe(`/events/${EVENT_ID}/admin/transfers/t-1`),
    );
  });

  it('расформировывает трансфер через подтверждение', async () => {
    const transfer: Transfer = makeTransfer({
      id: 't-1',
      members: [makeMember({ application_id: 'app-a' })],
    });
    api.fetchAdminTransfers.mockResolvedValue([transfer]);
    renderEditor(
      `/events/${EVENT_ID}/admin/transfers/t-1/edit`,
      '/events/:id/admin/transfers/:tid/edit',
    );
    await userEvent.click(await screen.findByRole('button', { name: 'Расформировать трансфер' }));
    expect(
      await screen.findByRole('heading', { name: 'Расформировать трансфер?' }),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Да, расформировать' }));
    expect(api.setAdminTransferMembers).toHaveBeenCalledWith(EVENT_ID, 't-1', []);
  });
});
