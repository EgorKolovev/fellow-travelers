import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { coordinates, type Coordinates } from '../../lib/coordinates';
import { openExternal } from '../../lib/links';
import { yandexMapsUrl } from '../../lib/maps';
import { Button, ButtonGroup } from '../Button/Button';
import styles from './LocationPicker.module.css';

interface Props {
  address: string;
  initial: Coordinates | null;
  onConfirm: (point: Coordinates) => void;
  onCancel: () => void;
}

export function LocationPicker({ address, initial, onConfirm, onCancel }: Props) {
  const key = import.meta.env.VITE_YANDEX_MAPS_API_KEY?.trim();
  // Отдельный origin сохраняет HTTP Referer для проверки ключа и изолирует сессию Telegram.
  const mapUrl = new URL('/event-map.html', window.location.origin);
  mapUrl.port = import.meta.env.DEV ? String(Number(window.location.port) + 1) : '8443';
  const mapOrigin = mapUrl.origin;
  const dialog = useRef<HTMLDialogElement>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const [selected, setSelected] = useState(initial);
  const [status, setStatus] = useState(
    key && mapOrigin !== window.location.origin ? 'loading' : 'unavailable',
  );

  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);

  useEffect(() => {
    if (!key) return;
    const timeout = window.setTimeout(() => setStatus('unavailable'), 15000);
    function receive(event: MessageEvent) {
      const source = frame.current?.contentWindow;
      if (!source || event.source !== source || event.origin !== mapOrigin) return;
      if (event.data?.type === 'map-ready') {
        window.clearTimeout(timeout);
        setStatus('ready');
      } else if (event.data?.type === 'map-error') {
        window.clearTimeout(timeout);
        setStatus('unavailable');
      } else if (event.data?.type === 'map-select') {
        const point = coordinates(event.data);
        if (point) setSelected(point);
      }
    }
    window.addEventListener('message', receive);
    return () => {
      window.clearTimeout(timeout);
      window.removeEventListener('message', receive);
    };
  }, [key, mapOrigin]);

  return createPortal(
    <dialog
      ref={dialog}
      aria-label="Адрес мероприятия на карте"
      className={styles.picker}
      onCancel={(event) => {
        event.preventDefault();
        onCancel();
      }}
    >
      <h2>Укажите точку на карте</h2>
      <p className={styles.address}>{address}</p>
      {status === 'unavailable' ? (
        <>
          <p role="alert">
            Встроенная карта недоступна.{' '}
            {initial ? 'Метка сохранена.' : 'Адрес можно сохранить без метки.'}
          </p>
          <Button onClick={() => openExternal(yandexMapsUrl({ address, ...initial }))}>
            Открыть в Яндекс Картах
          </Button>
        </>
      ) : (
        <>
          <p role="status">
            {status === 'loading'
              ? 'Загрузка карты…'
              : selected
                ? 'Точка указана'
                : 'Нажмите на место проведения мероприятия'}
          </p>
          <iframe
            ref={frame}
            title="Яндекс Карты"
            sandbox="allow-scripts allow-same-origin"
            referrerPolicy="no-referrer"
            src={mapUrl.href}
            onLoad={() =>
              frame.current?.contentWindow?.postMessage(
                { type: 'init-map', key, initial },
                mapOrigin,
              )
            }
            onError={() => setStatus('unavailable')}
          />
        </>
      )}
      <ButtonGroup>
        <Button variant="secondary" onClick={onCancel}>
          Отмена
        </Button>
        {status !== 'unavailable' && (
          <Button
            disabled={!selected || status !== 'ready'}
            onClick={() => selected && onConfirm(selected)}
          >
            Подтвердить
          </Button>
        )}
      </ButtonGroup>
    </dialog>,
    document.body,
  );
}
