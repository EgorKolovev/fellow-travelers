import { describe, expect, it } from 'vitest';
import { makeEvent } from '../../test/events';
import {
  apiFieldsToForm,
  CHAT_URL_ERROR,
  DATES_ORDER_ERROR,
  datesOrderError,
  EMPTY_EVENT_FORM,
  eventToForm,
  formToCreate,
  formToUpdate,
  validateEventForm,
  type EventFormValues,
} from './eventForm';

const filled: EventFormValues = {
  ...EMPTY_EVENT_FORM,
  title: ' Слёт ',
  starts_on: '2026-08-22',
  ends_on: '2026-08-24',
  destination_address: 'Отель',
  meeting_instruction: 'Ждём у стойки',
};

describe('datesOrderError', () => {
  it('окончание раньше начала — ошибка', () => {
    expect(datesOrderError({ starts_on: '2026-11-14', ends_on: '2026-11-12' })).toBe(
      'Дата окончания раньше даты начала',
    );
  });

  it.each([
    ['2026-11-14', '2026-11-14'],
    ['2026-11-12', '2026-11-14'],
    ['', '2026-11-12'],
    ['2026-11-14', ''],
    ['', ''],
  ])('без ошибки: начало %j, окончание %j', (starts_on, ends_on) => {
    expect(datesOrderError({ starts_on, ends_on })).toBeUndefined();
  });

  it('тот же текст, что в validateEventForm', () => {
    expect(validateEventForm({ ...filled, ends_on: '2026-08-21' }).ends_on).toBe(DATES_ORDER_ERROR);
  });
});

describe('validateEventForm', () => {
  it('пустая форма — обязательные поля', () => {
    expect(Object.keys(validateEventForm(EMPTY_EVENT_FORM)).sort()).toEqual(
      ['destination_address', 'ends_on', 'meeting_instruction', 'starts_on', 'title'].sort(),
    );
  });

  it('заполненная — без ошибок', () => {
    expect(validateEventForm(filled)).toEqual({});
  });

  it('окончание раньше начала', () => {
    expect(validateEventForm({ ...filled, ends_on: '2026-08-21' })).toEqual({
      ends_on: 'Дата окончания раньше даты начала',
    });
  });

  it('чат — только https://t.me/…', () => {
    expect(validateEventForm({ ...filled, chat_url: 'https://evil.com/x' }).chat_url).toBe(
      CHAT_URL_ERROR,
    );
    expect(validateEventForm({ ...filled, chat_url: 'https://t.me/+abc' })).toEqual({});
  });

  it.each([
    'https://t.me/proxy?server=1.2.3.4&port=443&secret=abc',
    'https://t.me/share/url?url=https://evil.com',
    'https://t.me/some_bot?start=abc',
    'https://t.me/chat_room#frag',
    'https://t.me/abcd',
    'https://t.me.evil.com/chat_room',
    'http://t.me/chat_room',
  ])('служебная или чужая ссылка не проходит: %s', (chat_url) => {
    expect(validateEventForm({ ...filled, chat_url }).chat_url).toBe(CHAT_URL_ERROR);
  });

  it.each(['https://t.me/joinchat/abc', 'https://t.me/geleng_chat', ' https://t.me/+abc '])(
    'ссылка на чат проходит: %s',
    (chat_url) => {
      expect(validateEventForm({ ...filled, chat_url })).toEqual({});
    },
  );
});

describe('formToCreate', () => {
  it('пустой чат → null, пробелы обрезаны', () => {
    expect(formToCreate(filled)).toEqual({
      title: 'Слёт',
      starts_on: '2026-08-22',
      ends_on: '2026-08-24',
      destination: { address: 'Отель' },
      meeting_instruction: 'Ждём у стойки',
      chat_url: null,
    });
  });

  it('координаты попадают в точки', () => {
    expect(
      formToCreate({
        ...filled,
        destination_coords: { lat: 44.56, lon: 38.08 },
      }),
    ).toMatchObject({
      destination: { address: 'Отель', lat: 44.56, lon: 38.08 },
    });
  });
});

describe('formToUpdate', () => {
  const event = makeEvent({ chat_url: 'https://t.me/+chat' });

  it('без изменений — пустое тело', () => {
    expect(formToUpdate(eventToForm(event), event)).toEqual({});
  });

  it('только изменённые поля', () => {
    const v = { ...eventToForm(event), title: 'Новое', ends_on: '2026-08-25' };
    expect(formToUpdate(v, event)).toEqual({ title: 'Новое', ends_on: '2026-08-25' });
  });

  it('очистили чат → chat_url: null', () => {
    expect(formToUpdate({ ...eventToForm(event), chat_url: '' }, event)).toEqual({
      chat_url: null,
    });
  });

  it('только координаты — обновляет точку, не трогая адрес', () => {
    const v = { ...eventToForm(event), destination_coords: { lat: 44.56, lon: 38.08 } };
    expect(formToUpdate(v, event)).toEqual({
      destination: { address: 'Геленджик, ул. Курортная, 1', lat: 44.56, lon: 38.08 },
    });
  });
});

describe('apiFieldsToForm', () => {
  it('вложенные ключи бэкенда → поля формы', () => {
    expect(
      apiFieldsToForm({
        'destination.address': 'Обязательное поле',
        'destination.lat': 'Укажите обе координаты или ни одной',
        ends_on: 'Дата окончания раньше даты начала',
        unknown: 'x',
      }),
    ).toEqual({
      destination_address: 'Обязательное поле',
      destination_coords: 'Укажите обе координаты или ни одной',
      ends_on: 'Дата окончания раньше даты начала',
    });
  });
});
