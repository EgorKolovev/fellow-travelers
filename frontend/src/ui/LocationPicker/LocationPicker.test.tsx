import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LocationPicker } from './LocationPicker';

const address = 'Город, дом 1';
function picker(initial: { lat: number; lon: number } | null = null) {
  const confirm = vi.fn();
  const cancel = vi.fn();
  render(
    <LocationPicker address={address} initial={initial} onConfirm={confirm} onCancel={cancel} />,
  );
  function send(data: unknown, origin?: string, source?: Window) {
    const frame = screen.getByTitle('Яндекс Карты') as HTMLIFrameElement;
    fireEvent(
      window,
      new MessageEvent('message', {
        source: source ?? frame.contentWindow,
        origin: origin ?? new URL(frame.src).origin,
        data,
      }),
    );
  }
  return { confirm, cancel, send };
}

describe('LocationPicker', () => {
  beforeEach(() => {
    vi.stubEnv('VITE_YANDEX_MAPS_API_KEY', 'test');
    // jsdom не во всех версиях поддерживает модальные окна.
    HTMLDialogElement.prototype.showModal ??= function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close ??= function () {
      this.open = false;
    };
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it('без ключа оставляет адрес и предлагает внешний поиск без загрузки SDK', async () => {
    vi.stubEnv('VITE_YANDEX_MAPS_API_KEY', '');
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    const { cancel } = picker();
    expect(screen.queryByTitle('Яндекс Карты')).not.toBeInTheDocument();
    await userEvent.click(screen.getByText('Открыть в Яндекс Картах'));
    expect(open).toHaveBeenCalledWith(
      'https://yandex.ru/maps/?text=' + encodeURIComponent(address),
      '_blank',
      'noopener',
    );
    await userEvent.click(screen.getByText('Отмена'));
    expect(cancel).toHaveBeenCalledOnce();
  });

  it('ошибка SDK не блокирует ввод адреса', () => {
    const { send } = picker();
    send({ type: 'map-error' });
    expect(screen.getByRole('alert')).toHaveTextContent('без метки');
    expect(screen.queryByText('Подтвердить')).not.toBeInTheDocument();
  });

  it('при зависании карты сохраняет старую точку и открывает её во внешних Картах', () => {
    vi.useFakeTimers();
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    const { confirm, cancel } = picker({ lat: 56.84, lon: 60.6 });
    expect(screen.getByRole('button', { name: 'Подтвердить' })).toBeDisabled();
    act(() => vi.advanceTimersByTime(15000));
    expect(screen.queryByTitle('Яндекс Карты')).not.toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Метка сохранена');
    fireEvent.click(screen.getByText('Открыть в Яндекс Картах'));
    expect(new URL(String(open.mock.calls[0]?.[0])).searchParams.get('pt')).toBe('60.6,56.84');
    fireEvent.click(screen.getByText('Отмена'));
    expect(confirm).not.toHaveBeenCalled();
    expect(cancel).toHaveBeenCalledOnce();
  });

  it('передаёт только подтверждённые координаты своего iframe', async () => {
    const { send, confirm } = picker();
    send({ type: 'map-ready' });
    send({ type: 'map-select', lat: 91, lon: 30 });
    send({ type: 'map-select', lat: 55, lon: 37 }, 'https://unknown.example');
    send({ type: 'map-select', lat: 55, lon: 30 }, 'null');
    send({ type: 'map-select', lat: 55, lon: 30 }, window.location.origin);
    send({ type: 'map-select', lat: 55, lon: 30 }, undefined, window);
    expect(screen.getByRole('button', { name: 'Подтвердить' })).toBeDisabled();
    send({ type: 'map-select', lat: 55, lon: 30 });
    send({ type: 'map-select', lat: 57, lon: 60 });
    expect(confirm).not.toHaveBeenCalled();
    await userEvent.click(screen.getByText('Подтвердить'));
    expect(confirm).toHaveBeenCalledWith({ lat: 57, lon: 60 });
  });

  it('отмена правки не изменяет ранее выбранную точку', async () => {
    const { send, confirm, cancel } = picker({ lat: 55, lon: 30 });
    send({ type: 'map-ready' });
    send({ type: 'map-select', lat: 57, lon: 60 });
    await userEvent.click(screen.getByText('Отмена'));
    expect(cancel).toHaveBeenCalledOnce();
    expect(confirm).not.toHaveBeenCalled();
  });
});
