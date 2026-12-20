import { ArrowRight } from 'lucide-react';
import { isApiErrorCode } from '../../api/errors';
import { useSaveProviderTrip, useSearchProviderTrips, useTrips } from '../../api/hooks';
import type { Location, ProviderTrip, Trip } from '../../api/types';
import {
  arrivalPointLabel,
  compactTripNumber,
  departurePointLabel,
  formatTripNumber,
  locationKindForMode,
  modeLabel,
  normalizeTripNumberInput,
  TRIP_MODES,
  tripModeIcon,
  tripNumberLabel,
  tripNumberPlaceholder,
  type TripMode,
} from '../../lib/trip';
import { Button } from '../../ui/Button/Button';
import { EmptyState } from '../../ui/EmptyState/EmptyState';
import { Form, FormFooter } from '../../ui/Form/Form';
import { Icon } from '../../ui/Icon/Icon';
import { Option } from '../../ui/Option/Option';
import { Screen } from '../../ui/Screen/Screen';
import { Skeleton } from '../../ui/Skeleton/Skeleton';
import { TextInput } from '../../ui/TextInput/TextInput';
import { TripInfo } from '../../ui/TripInfo/TripInfo';
import { TripOption } from '../../ui/TripOption/TripOption';
import { LocationPicker } from '../TripForm/LocationPicker';
import { EventErrorScreen } from '../ErrorScreen/EventErrorScreen';
import styles from './ApplicationWizard.module.css';
import { arrivalCities, departureCities, tripsFromCity } from './tripChoice';
import { WizardHeader } from './WizardHeader';

const STEP = 2;
const FROM_TITLE = 'Откуда едете?';
const PROVIDER_UNAVAILABLE =
  'Сервис поиска рейсов недоступен. Попробуйте позже или выберите рейс из списка организатора';

/** Под-экраны шага «Рейс». */
export type TripView =
  { name: 'cities' } | { name: 'city'; city: string } | { name: 'search' } | { name: 'results' };

/** Запрос поиска рейса или поезда у поставщика. */
export interface ProviderQuery {
  mode: TripMode;
  departure: Location | null;
  arrival: Location | null;
  /** `YYYY-MM-DD` — дата отправления в поясе точки отправления. */
  date: string;
  /** Необязательный фильтр по номеру. */
  number: string;
}

interface Props {
  eventId: string;
  view: TripView;
  query: ProviderQuery;
  onQueryChange: (query: ProviderQuery) => void;
  /** Перейти на под-экран шага. */
  onOpen: (view: TripView) => void;
  onPick: (trip: Trip) => void;
  onBack: () => void;
  /** Имя экрана, на который ведёт ссылка «назад». */
  backLabel: string;
  /** Сообщение над списком (например, выбранный рейс больше недоступен). */
  notice?: string | null;
}

/** «Город → город»: если прибытие в один город — с ним, иначе только город отправления. */
function routeSubtitle(city: string, trips: Trip[]): string {
  const arrivals = arrivalCities(trips);
  return arrivals.length === 1 ? `${city} → ${arrivals[0]}` : city;
}

function TripList({ trips, onPick }: { trips: Trip[]; onPick: (trip: Trip) => void }) {
  const showsProvider = trips.some((trip) => trip.source === 'provider');
  return (
    <>
      <ul className={styles.list}>
        {trips.map((trip) => (
          <li key={trip.id}>
            <TripOption trip={trip} withDate onClick={() => onPick(trip)} />
          </li>
        ))}
      </ul>
      {showsProvider && (
        <p className={styles.attribution}>
          Данные предоставлены сервисом{' '}
          <a href="https://rasp.yandex.ru/" target="_blank" rel="noopener noreferrer">
            Яндекс.Расписания
          </a>
        </p>
      )}
    </>
  );
}

interface SearchFormProps {
  query: ProviderQuery;
  onQueryChange: (query: ProviderQuery) => void;
  onSubmit: () => void;
  onBack: () => void;
  backLabel: string;
}

/** Форма поиска у поставщика: вид транспорта, две точки маршрута, дата и необязательный номер. */
function ProviderSearchForm({
  query,
  onQueryChange,
  onSubmit,
  onBack,
  backLabel,
}: SearchFormProps) {
  const kind = locationKindForMode(query.mode);
  const ready = query.departure !== null && query.arrival !== null && query.date !== '';

  /** Вид транспорта меняет вид точек: выбранные аэропорты/вокзалы больше не подходят. */
  function setMode(mode: TripMode) {
    if (mode === query.mode) return;
    onQueryChange({ ...query, mode, departure: null, arrival: null, number: '' });
  }

  return (
    <Screen>
      <WizardHeader
        step={STEP}
        title="Найдите рейс"
        subtitle="Выберите маршрут и дату — покажем расписание поставщика"
        backLabel={backLabel}
        onBack={onBack}
      />
      <Form onSubmit={() => ready && onSubmit()}>
        <fieldset className={styles.mode}>
          <legend className={styles.modeLegend}>Вид транспорта</legend>
          <div className={styles.modeButtons}>
            {TRIP_MODES.map((mode) => {
              const ModeIcon = tripModeIcon(mode);
              return (
                <button
                  key={mode}
                  type="button"
                  className={`${styles.modeButton} ${
                    query.mode === mode ? styles.modeButtonActive : ''
                  }`}
                  aria-pressed={query.mode === mode}
                  onClick={() => setMode(mode)}
                >
                  <Icon icon={ModeIcon} size={20} />
                  {modeLabel(mode)}
                </button>
              );
            })}
          </div>
        </fieldset>
        <LocationPicker
          key={`departure-${query.mode}`}
          label={departurePointLabel(query.mode)}
          kind={kind}
          value={query.departure}
          onChange={(departure) => onQueryChange({ ...query, departure })}
        />
        <LocationPicker
          key={`arrival-${query.mode}`}
          label={arrivalPointLabel(query.mode)}
          kind={kind}
          value={query.arrival}
          onChange={(arrival) => onQueryChange({ ...query, arrival })}
        />
        <TextInput
          label="Дата отправления"
          type="date"
          value={query.date}
          onChange={(date) => onQueryChange({ ...query, date })}
          required
        />
        <TextInput
          label={tripNumberLabel(query.mode)}
          value={query.number}
          onChange={(number) =>
            onQueryChange({ ...query, number: normalizeTripNumberInput(number, query.mode) })
          }
          placeholder={tripNumberPlaceholder(query.mode)}
          hint="Необязательно. Без номера покажем все рейсы маршрута"
          autoCapitalize="characters"
          autoComplete="off"
          maxLength={10}
        />
        <FormFooter>
          <Button type="submit" arrow={<Icon icon={ArrowRight} />} disabled={!ready}>
            Найти
          </Button>
        </FormFooter>
      </Form>
    </Screen>
  );
}

interface ResultsProps {
  eventId: string;
  query: ProviderQuery;
  onPick: (trip: Trip) => void;
  onBack: () => void;
  backLabel: string;
}

function searchErrorText(error: unknown): string {
  if (isApiErrorCode(error, 'TRIP_PROVIDER_UNAVAILABLE')) return PROVIDER_UNAVAILABLE;
  return error instanceof Error ? error.message : 'Не удалось выполнить поиск';
}

function saveErrorText(error: unknown): string | null {
  if (!error) return null;
  // Сохранение не ходит к поставщику: тексты ошибок API (включая 503 инфраструктуры) — как есть.
  return error instanceof Error ? error.message : 'Не удалось сохранить рейс';
}

/** Результаты поиска у поставщика: выбор сохраняет рейс в группу и продолжает мастер. */
function ProviderResults({ eventId, query, onPick, onBack, backLabel }: ResultsProps) {
  const ready = query.departure !== null && query.arrival !== null && query.date !== '';
  const params = {
    mode: query.mode,
    departure_location_id: query.departure?.id ?? '',
    arrival_location_id: query.arrival?.id ?? '',
    date: query.date,
    ...(query.number.trim() ? { number: compactTripNumber(query.number) } : {}),
  };
  const search = useSearchProviderTrips(eventId, params, { enabled: ready });
  const save = useSaveProviderTrip(eventId);

  function pick(trip: ProviderTrip) {
    if (!query.departure || !query.arrival) return;
    save.mutate(
      {
        mode: trip.mode,
        provider_ref: trip.provider_ref,
        number: trip.number,
        departure_location_id: query.departure.id,
        arrival_location_id: query.arrival.id,
        scheduled_departure: trip.scheduled_departure,
        scheduled_arrival: trip.scheduled_arrival,
      },
      { onSuccess: onPick },
    );
  }

  if (search.isFetching) {
    return (
      <Screen>
        <WizardHeader
          step={STEP}
          title="Ищем рейс"
          subtitle="Проверяем расписание у поставщика"
          backLabel={backLabel}
          onBack={onBack}
        />
        <div className={styles.content} aria-busy="true">
          <Skeleton count={2} />
        </div>
      </Screen>
    );
  }

  if (search.error) {
    return (
      <Screen>
        <WizardHeader
          step={STEP}
          title="Не удалось найти рейсы"
          subtitle="Проверьте маршрут и дату"
          backLabel={backLabel}
          onBack={onBack}
        />
        <div className={styles.content}>
          <p className={styles.notice} role="alert">
            {searchErrorText(search.error)}
          </p>
        </div>
      </Screen>
    );
  }

  const found = search.data;
  const first = found?.[0];
  if (!first) {
    return (
      <Screen>
        <WizardHeader
          step={STEP}
          title="Мы не нашли рейсы"
          subtitle="Проверьте маршрут и дату. Если рейса нет в списке — напишите организатору"
          backLabel={backLabel}
          onBack={onBack}
        />
      </Screen>
    );
  }

  const saveNotice = save.error && (
    <p className={styles.notice} role="alert">
      {saveErrorText(save.error)}
    </p>
  );

  if (found.length === 1) {
    return (
      <Screen>
        <WizardHeader step={STEP} title="Это ваш рейс?" backLabel={backLabel} onBack={onBack} />
        <div className={styles.content} aria-busy={save.isPending || undefined}>
          {saveNotice}
          <TripInfo trip={first} />
        </div>
        <div className={styles.footer}>
          <Button onClick={() => pick(first)} disabled={save.isPending}>
            Да
          </Button>
          <Button variant="secondary" onClick={onBack} disabled={save.isPending}>
            Нет
          </Button>
        </div>
      </Screen>
    );
  }

  const route = `${query.departure?.city ?? ''} → ${query.arrival?.city ?? ''}`;
  return (
    <Screen>
      <WizardHeader
        step={STEP}
        title="Выберите рейс"
        subtitle={`${modeLabel(query.mode)} · ${route}`}
        backLabel={backLabel}
        onBack={onBack}
      />
      <div className={styles.content} aria-busy={save.isPending || undefined}>
        {saveNotice}
        <ul className={styles.list}>
          {found.map((trip) => (
            <li key={trip.provider_ref} className={styles.flightCard}>
              <TripInfo trip={trip} />
              <Button variant="secondary" onClick={() => pick(trip)} disabled={save.isPending}>
                Выбрать рейс {formatTripNumber(trip.number, trip.mode)}
              </Button>
            </li>
          ))}
        </ul>
      </div>
    </Screen>
  );
}

/** Шаг 2 «Рейс»: выбор из рейсов группы — по городу отправления или поиск по маршруту. */
export function TripStep({
  eventId,
  view,
  query,
  onQueryChange,
  onOpen,
  onPick,
  onBack,
  backLabel,
  notice,
}: Props) {
  const { data: trips, error, isPending, isFetching, refetch } = useTrips(eventId);

  if (isPending) {
    return (
      <Screen>
        <WizardHeader step={STEP} title={FROM_TITLE} backLabel={backLabel} onBack={onBack} />
        <div className={styles.content} aria-busy="true">
          <Skeleton count={4} />
        </div>
      </Screen>
    );
  }
  if (error) {
    return <EventErrorScreen error={error} eventId={eventId} onRetry={() => void refetch()} />;
  }

  const noticeLine = notice && (
    <p className={styles.notice} role="alert">
      {notice}
    </p>
  );

  switch (view.name) {
    case 'cities': {
      const arrivals = arrivalCities(trips);
      const cities = departureCities(trips);
      const subtitle =
        arrivals.length === 1
          ? `Выберите город, из которого едете в ${arrivals[0]}`
          : 'Выберите город, из которого едете';
      return (
        <Screen>
          <WizardHeader
            step={STEP}
            title={FROM_TITLE}
            subtitle={subtitle}
            backLabel={backLabel}
            onBack={onBack}
          />
          <div className={styles.content}>
            {noticeLine}
            <ul className={styles.list}>
              <li>
                <Option
                  title="Найти рейс или поезд по маршруту"
                  onClick={() => onOpen({ name: 'search' })}
                />
              </li>
              {cities.map((city) => (
                <li key={city}>
                  <Option title={city} onClick={() => onOpen({ name: 'city', city })} />
                </li>
              ))}
            </ul>
            {cities.length === 0 && (
              <>
                <EmptyState
                  title="Организатор ещё не добавил рейсы"
                  text="Можно найти рейс или поезд по маршруту и дате или написать организатору"
                />
                <Button variant="secondary" onClick={() => void refetch()} disabled={isFetching}>
                  Обновить
                </Button>
              </>
            )}
          </div>
        </Screen>
      );
    }

    case 'city': {
      const fromCity = tripsFromCity(trips, view.city);
      return (
        <Screen>
          <WizardHeader
            step={STEP}
            title="Выберите рейс"
            subtitle={routeSubtitle(view.city, fromCity)}
            backLabel={backLabel}
            onBack={onBack}
          />
          <div className={styles.content}>
            {fromCity.length > 0 ? (
              <TripList trips={fromCity} onPick={onPick} />
            ) : (
              <EmptyState title="Рейсов из этого города больше нет" />
            )}
          </div>
        </Screen>
      );
    }

    case 'search':
      return (
        <ProviderSearchForm
          query={query}
          onQueryChange={onQueryChange}
          onSubmit={() => onOpen({ name: 'results' })}
          onBack={onBack}
          backLabel={backLabel}
        />
      );

    case 'results':
      return (
        <ProviderResults
          eventId={eventId}
          query={query}
          onPick={onPick}
          onBack={onBack}
          backLabel={backLabel}
        />
      );
  }
}
