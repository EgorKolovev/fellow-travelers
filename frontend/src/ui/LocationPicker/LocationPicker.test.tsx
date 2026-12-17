import { fireEvent, render, screen } from '@testing-library/react';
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
  function send(data: unknown, origin = 'null') {
    const source = (screen.getByTitle('Яндекс Карты') as HTMLIFrameElement).contentWindow;
    fireEvent(window, new MessageEvent('message', { source, origin, data }));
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

  it('передаёт только подтверждённые координаты своего iframe', async () => {
    const { send, confirm } = picker();
    send({ type: 'map-ready' });
    send({ type: 'map-select', lat: 91, lon: 30 });
    send({ type: 'map-select', lat: 55, lon: 37 }, 'https://unknown.example');
    fireEvent(
      window,
      new MessageEvent('message', {
        origin: 'null',
        source: window,
        data: { type: 'map-select', lat: 55, lon: 30 },
      }),
    );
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
