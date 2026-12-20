import { Plus, RefreshCw } from 'lucide-react';
import { useId } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router';
import { useAdminBoard, useEvent } from '../../api/hooks';
import type { BoardTrip, Trip } from '../../api/types';
import { plural } from '../../lib/datetime';
import { useBack, useReplaceSearch } from '../../lib/useBack';
import { Button } from '../../ui/Button/Button';
import { EmptyState } from '../../ui/EmptyState/EmptyState';
import { Icon } from '../../ui/Icon/Icon';
import { Screen } from '../../ui/Screen/Screen';
import { ScreenHeader } from '../../ui/ScreenHeader/ScreenHeader';
import { Skeleton } from '../../ui/Skeleton/Skeleton';
import { TripInfo } from '../../ui/TripInfo/TripInfo';
import { EventErrorScreen, NotAdminScreen } from '../ErrorScreen/EventErrorScreen';
import {
  readTripFilters,
  setTripArrival,
  toggleTripStatus,
  TRIP_STATUS_FILTERS,
} from '../AdminHub/admin';
import styles from './Trips.module.css';

const PEOPLE = ['человек', 'человека', 'человек'] as const;

/** Уникальные точки прибытия рейсов — для фильтра. */
function arrivalPoints(trips: readonly Trip[]): { id: string; label: string }[] {
  const byId = new Map<string, string>();
  for (const trip of trips) {
    byId.set(
      trip.arrival_location.id,
      `${trip.arrival_location.city} · ${trip.arrival_location.code}`,
    );
  }
  return [...byId.entries()]
    .map(([id, label]) => ({ id, label }))
    .sort((a, b) => a.label.localeCompare(b.label, 'ru'));
}

/** Рейсы группы и табло: расписание, статусы, количество людей и переходы. */
export function Trips() {
  const eventId = useParams().id ?? '';
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const replaceSearch = useReplaceSearch();
  const back = useBack(`/events/${eventId}/admin`);
  const event = useEvent(eventId);
  const isAdmin = event.data?.is_admin === true;
  const board = useAdminBoard(eventId, {}, { enabled: isAdmin });
  const arrivalSelectId = useId();
  const { status, arrival } = readTripFilters(searchParams);
  const selectedStatuses = new Set(status);
  const filtered = status.length > 0 || arrival !== undefined;
  const allTrips = board.data?.trips ?? [];
  const points = arrivalPoints(allTrips.map((item) => item.trip));
  const visible = allTrips.filter(
    (item) =>
      (status.length === 0 || status.includes(item.trip.status)) &&
      (!arrival || item.trip.arrival_location.id === arrival),
  );
  const base = `/events/${eventId}/admin/trips`;

  if (event.isPending || (isAdmin && board.isPending)) {
    return (
      <Screen onBack={back}>
        <ScreenHeader eyebrow="Администратор" title="Рейсы и табло" />
        <div className={styles.content} aria-busy="true">
          <Skeleton height={54} />
          <Skeleton height={160} count={2} />
        </div>
      </Screen>
    );
  }
  const error = event.error ?? board.error;
  if (error) {
    const retry = () => void (event.error ? event.refetch() : board.refetch());
    return <EventErrorScreen error={error} eventId={eventId} onRetry={retry} onBack={back} />;
  }
  const loadedEvent = event.data;
  if (!loadedEvent) return null;
  if (!loadedEvent.is_admin) return <NotAdminScreen eventId={eventId} onBack={back} />;

  const add = () => void navigate(`${base}/new`);
  const refresh = () => void board.refetch();

  return (
    <Screen onBack={back}>
      <ScreenHeader
        eyebrow="Администратор"
        title="Рейсы и табло"
        subtitle="Расписание, статусы и количество людей"
      />
      <div className={styles.content}>
        <Button icon={<Icon icon={Plus} />} onClick={add}>
          Добавить рейс
        </Button>

        <div className={styles.filters}>
          <fieldset className={styles.chips}>
            <legend className={styles.srOnly}>Статус рейса</legend>
            {TRIP_STATUS_FILTERS.map(({ id, label }) => (
              <button
                key={id}
                type="button"
                className={`${styles.chip} ${selectedStatuses.has(id) ? styles.chipActive : ''}`}
                aria-pressed={selectedStatuses.has(id)}
                onClick={() => replaceSearch(toggleTripStatus(searchParams, id))}
              >
                {label}
              </button>
            ))}
          </fieldset>
          <div className={styles.select}>
            <label className={styles.selectLabel} htmlFor={arrivalSelectId}>
              Точка прибытия
            </label>
            <select
              id={arrivalSelectId}
              className={styles.selectInput}
              value={arrival ?? ''}
              onChange={(e) => replaceSearch(setTripArrival(searchParams, e.target.value))}
            >
              <option value="">Все точки</option>
              {points.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
              {arrival && !points.some((item) => item.id === arrival) && (
                <option value={arrival}>Выбранная точка</option>
              )}
            </select>
          </div>
        </div>

        {visible.length === 0 ? (
          <EmptyState
            title={filtered ? 'Рейсов не нашли' : 'Рейсов пока нет'}
            text={
              filtered
                ? 'Измените фильтры или добавьте рейсы группы'
                : 'Добавьте рейсы, которыми едут участники'
            }
          />
        ) : (
          <ul className={styles.list} aria-label="Рейсы группы">
            {visible.map((item: BoardTrip) => (
              <li key={item.trip.id}>
                <article className={styles.card} aria-label={`Рейс ${item.trip.number}`}>
                  <TripInfo
                    trip={item.trip}
                    bare
                    onEdit={() => void navigate(`${base}/${item.trip.id}`)}
                    editLabel="Изменить рейс"
                  />
                  {item.people > 0 && (
                    <div className={styles.actions}>
                      <Button
                        variant="secondary"
                        onClick={() =>
                          void navigate(
                            `/events/${eventId}/admin?tab=participants&trip=${item.trip.id}`,
                          )
                        }
                      >
                        Участники рейса · {item.people} {plural(item.people, PEOPLE)}
                      </Button>
                    </div>
                  )}
                </article>
              </li>
            ))}
          </ul>
        )}

        <div className={styles.footer}>
          <Button
            variant="secondary"
            icon={<Icon icon={RefreshCw} />}
            onClick={refresh}
            disabled={board.isFetching}
          >
            Обновить
          </Button>
        </div>
      </div>
    </Screen>
  );
}
