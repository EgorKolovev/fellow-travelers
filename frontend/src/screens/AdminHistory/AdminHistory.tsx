import { useParams } from 'react-router';
import { useAdminHistory, useEvent } from '../../api/hooks';
import { Button } from '../../ui/Button/Button';
import { EmptyState } from '../../ui/EmptyState/EmptyState';
import { Screen } from '../../ui/Screen/Screen';
import { ScreenHeader } from '../../ui/ScreenHeader/ScreenHeader';
import { Skeleton } from '../../ui/Skeleton/Skeleton';
import { useBack } from '../../lib/useBack';
import { EventErrorScreen, NotAdminScreen } from '../ErrorScreen/EventErrorScreen';
import {
  historyActor,
  historyDetails,
  historyReason,
  historyTime,
  historyTitle,
} from './historyView';
import styles from './AdminHistory.module.css';

/** История заявок и трансферов группы (только организатор). */
export function AdminHistory() {
  const eventId = useParams().id ?? '';
  const back = useBack(`/events/${eventId}/admin`);
  const event = useEvent(eventId);
  const isAdmin = event.data?.is_admin === true;
  const history = useAdminHistory(eventId, { enabled: isAdmin });

  if (event.isPending || (isAdmin && history.isPending)) {
    return (
      <Screen onBack={back}>
        <ScreenHeader eyebrow="Администратор" title="История изменений" />
        <div className={styles.content} aria-busy="true">
          <Skeleton height={88} count={4} />
        </div>
      </Screen>
    );
  }
  const error = event.error ?? (history.error && !history.data ? history.error : null);
  if (error) {
    const retry = () => void (event.error ? event.refetch() : history.refetch());
    return <EventErrorScreen error={error} eventId={eventId} onRetry={retry} onBack={back} />;
  }
  const loadedEvent = event.data;
  if (!loadedEvent) return null;
  if (!loadedEvent.is_admin) return <NotAdminScreen eventId={eventId} onBack={back} />;

  const entries = history.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <Screen onBack={back}>
      <ScreenHeader
        eyebrow="Администратор"
        title="История изменений"
        subtitle={loadedEvent.title}
      />
      <div className={styles.content}>
        {entries.length === 0 ? (
          <EmptyState
            title="Пока без изменений"
            text="Здесь появятся отправленные заявки, трансферы и правки рейсов"
          />
        ) : (
          <ul className={styles.list} aria-label="История изменений">
            {entries.map((entry) => {
              const reason = historyReason(entry);
              const details = historyDetails(entry);
              return (
                <li key={entry.seq} className={styles.card}>
                  <div className={styles.head}>
                    <p className={styles.title}>{historyTitle(entry)}</p>
                    <time className={styles.time} dateTime={entry.occurred_at}>
                      {historyTime(entry)}
                    </time>
                  </div>
                  <p className={styles.actor}>{historyActor(entry)}</p>
                  {details && <p className={styles.details}>{details}</p>}
                  {reason && <p className={styles.reason}>{reason}</p>}
                </li>
              );
            })}
          </ul>
        )}
        {history.hasNextPage && (
          <Button
            variant="secondary"
            onClick={() => void history.fetchNextPage()}
            disabled={history.isFetchingNextPage}
          >
            Показать ещё
          </Button>
        )}
        {history.error && entries.length > 0 && (
          <p className={styles.error} role="alert">
            Не удалось обновить историю: {history.error.message}
          </p>
        )}
      </div>
    </Screen>
  );
}
