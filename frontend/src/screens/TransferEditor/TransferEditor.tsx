import { useMemo, useState } from 'react';
import { useParams } from 'react-router';
import {
  useAdminParticipants,
  useAdminTransfers,
  useCreateAdminTransfer,
  useEvent,
  useSetAdminTransferMembers,
} from '../../api/hooks';
import type { AdminParticipant, Application, Transfer } from '../../api/types';
import { formatTime, plural } from '../../lib/datetime';
import { formatBaggage, formatName, formatWait } from '../../lib/format';
import { APPLICATION_STATUS_LABEL } from '../../lib/status';
import { formatTripNumber } from '../../lib/trip';
import { useBack, useReplace } from '../../lib/useBack';
import { Button } from '../../ui/Button/Button';
import { ConfirmScreen } from '../../ui/ConfirmScreen/ConfirmScreen';
import { EmptyState } from '../../ui/EmptyState/EmptyState';
import { Screen } from '../../ui/Screen/Screen';
import { ScreenHeader } from '../../ui/ScreenHeader/ScreenHeader';
import { SectionHeader } from '../../ui/SectionHeader/SectionHeader';
import { Skeleton } from '../../ui/Skeleton/Skeleton';
import { EventErrorScreen, NotAdminScreen } from '../ErrorScreen/EventErrorScreen';
import { transferNumbers } from '../AdminHub/admin';
import styles from './TransferEditor.module.css';

const MAX_PASSENGERS = 3;
const MAX_BAGGAGE = 2;

interface Candidate {
  application: Application;
  contact: AdminParticipant['contact'];
}

function candidateName(candidate: Candidate): string {
  return formatName(candidate.contact.first_name, candidate.contact.last_name);
}

function byArrival(a: Candidate, b: Candidate): number {
  return (
    Date.parse(a.application.trip.effective_arrival) -
    Date.parse(b.application.trip.effective_arrival)
  );
}

function candidateCaption(app: Application): string {
  const arrival = formatTime(app.trip.effective_arrival, app.trip.arrival_location.timezone);
  return [
    `${formatTripNumber(app.trip.number, app.trip.mode)} · ${arrival}`,
    formatBaggage(app.baggage_count),
    app.max_wait_minutes > 0 ? `ждёт ${formatWait(app.max_wait_minutes)}` : 'не ждёт',
  ].join(' · ');
}

/** Трансфер из заявок участников: ручное назначение (MVP, CAP-11). */
export function TransferEditor() {
  const { id: eventId = '', tid } = useParams();
  const isNew = tid === undefined;
  const replace = useReplace();
  const listPath = `/events/${eventId}/admin?tab=transfers`;
  const detailsPath = tid ? `/events/${eventId}/admin/transfers/${tid}` : listPath;
  const back = useBack(isNew ? listPath : detailsPath);
  const event = useEvent(eventId);
  const isAdmin = event.data?.is_admin === true;
  const participants = useAdminParticipants(eventId, {}, { enabled: isAdmin });
  const transfers = useAdminTransfers(eventId, { enabled: isAdmin });
  const create = useCreateAdminTransfer(eventId);
  const save = useSetAdminTransferMembers(eventId);
  const [selected, setSelected] = useState<Set<string> | null>(null);
  const [confirmDissolve, setConfirmDissolve] = useState(false);

  const transfer: Transfer | undefined = tid
    ? transfers.data?.find((t) => t.id === tid)
    : undefined;
  const number =
    transfer && transfers.data ? transferNumbers(transfers.data).get(transfer.id) : undefined;
  const departedIds = new Set(
    transfer?.members.filter((m) => m.departed_at !== null).map((m) => m.application_id) ?? [],
  );

  const candidates = useMemo(() => {
    const rows = (participants.data?.participants ?? [])
      .filter((p): p is AdminParticipant & { application: Application } => p.application !== null)
      .map((p) => ({ application: p.application, contact: p.contact }))
      .filter(({ application }) => {
        if (application.status === 'cancelled' || application.departed_at !== null) return false;
        if (isNew) return application.transfer_id === null;
        return application.transfer_id === null || application.transfer_id === transfer?.id;
      });
    return rows.sort(byArrival);
  }, [isNew, participants.data, transfer?.id]);

  // Начальный состав задаётся один раз, когда загрузились участники и трансфер.
  const loaded = participants.isSuccess && transfers.isSuccess && (isNew || transfer !== undefined);
  if (loaded && selected === null) {
    setSelected(
      new Set(
        transfer?.members.filter((m) => m.departed_at === null).map((m) => m.application_id) ?? [],
      ),
    );
  }

  if (event.isPending || (isAdmin && (participants.isPending || transfers.isPending))) {
    return (
      <Screen>
        <div className={styles.content} aria-busy="true">
          <Skeleton height={80} />
          <Skeleton height={96} count={3} />
        </div>
      </Screen>
    );
  }
  const error = event.error ?? participants.error ?? transfers.error;
  if (error) {
    const retry = () => {
      if (event.error) void event.refetch();
      else if (participants.error) void participants.refetch();
      else void transfers.refetch();
    };
    return <EventErrorScreen error={error} eventId={eventId} onRetry={retry} />;
  }
  const loadedEvent = event.data;
  if (!loadedEvent) return null;
  if (!loadedEvent.is_admin) return <NotAdminScreen eventId={eventId} />;

  if (transfer && transfer.status === 'departed') {
    return (
      <Screen center>
        <EmptyState title="Трансфер уже уехал" text="Состав уехавшего трансфера не меняется" />
        <Button onClick={() => replace(detailsPath)}>К трансферу</Button>
      </Screen>
    );
  }
  if (!isNew && !transfer) {
    return (
      <Screen center>
        <EmptyState
          title="Трансфер не найден"
          text="Возможно, его расформировали — посмотрите актуальный список"
        />
        <Button onClick={() => replace(listPath)}>Все трансферы</Button>
      </Screen>
    );
  }

  const chosen = selected ?? new Set<string>();
  const chosenCandidates = candidates.filter((c) => chosen.has(c.application.id));
  const passengers = chosenCandidates.reduce((sum, c) => sum + c.application.passengers, 0);
  const baggage = chosenCandidates.reduce((sum, c) => sum + c.application.baggage_count, 0);
  const overCapacity = passengers > MAX_PASSENGERS || baggage > MAX_BAGGAGE;
  const tooFew = chosen.size < 2;
  const pending = create.isPending || save.isPending;

  function toggle(id: string) {
    create.reset();
    save.reset();
    setSelected((current) => {
      const next = new Set(current ?? []);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function submit() {
    const ids = [...chosen];
    if (isNew) {
      create.mutate(ids, {
        onSuccess: (created) => replace(`/events/${eventId}/admin/transfers/${created.id}`),
      });
    } else if (transfer) {
      save.mutate({ transferId: transfer.id, applicationIds: ids }, { onSuccess: back });
    }
  }

  function dissolve() {
    if (!transfer) return;
    save.mutate(
      { transferId: transfer.id, applicationIds: [] },
      { onSuccess: () => replace(listPath) },
    );
  }

  if (confirmDissolve && transfer) {
    return (
      <ConfirmScreen
        title="Расформировать трансфер?"
        text="Участники вернутся в поиск попутчиков. Уехавшие останутся без трансфера"
        confirmLabel="Да, расформировать"
        pending={save.isPending}
        error={save.error?.message}
        onCancel={() => {
          save.reset();
          setConfirmDissolve(false);
        }}
        onConfirm={dissolve}
      />
    );
  }

  const mutationError = isNew ? create.error : save.error;
  const backLabel = isNew ? 'Управление группой' : number ? `Трансфер ${number}` : 'Трансфер';

  return (
    <Screen>
      <ScreenHeader
        eyebrow={backLabel}
        onBack={back}
        title={isNew ? 'Новый трансфер' : `Трансфер ${number ?? ''}`}
        subtitle="От двух заявок: до 3 пассажиров и 2 мест багажа"
      />
      <div className={styles.content}>
        <section className={styles.summary} aria-live="polite">
          <p className={styles.summaryLine}>
            {chosen.size} {plural(chosen.size, ['заявка', 'заявки', 'заявок'])} · {passengers} из{' '}
            {MAX_PASSENGERS} мест · багаж {baggage} из {MAX_BAGGAGE}
          </p>
          <p className={`${styles.caption} ${overCapacity ? styles.error : ''}`}>
            {overCapacity
              ? 'Не помещается в машину: уберите заявки или разместите их в другом трансфере'
              : 'Правила ожидания и точку прибытия проверим при сохранении'}
          </p>
          <p className={styles.caption}>Ручной состав не дополняется автоподбором</p>
        </section>

        {departedIds.size > 0 && (
          <section className={styles.fixed}>
            <SectionHeader title="Уже уехали" description="Остаются в составе автоматически" />
            <ul className={styles.memberList}>
              {transfer?.members
                .filter((m) => m.departed_at !== null)
                .map((m) => (
                  <li key={m.application_id} className={styles.member}>
                    {formatName(m.contact.first_name, m.contact.last_name)}
                    <span className={styles.caption}>
                      {formatTripNumber(m.trip_number, m.trip_mode)} · уехал
                    </span>
                  </li>
                ))}
            </ul>
          </section>
        )}

        {candidates.length === 0 ? (
          <EmptyState
            title={isNew ? 'Нет подходящих заявок' : 'Нет свободных заявок'}
            text="Сюда попадают участники, которые ещё не распределены в трансфер"
          />
        ) : (
          <ul className={styles.list} aria-label="Заявки для трансфера">
            {candidates.map((candidate) => {
              const { application } = candidate;
              const checked = chosen.has(application.id);
              const wouldExceed =
                !checked &&
                (passengers + application.passengers > MAX_PASSENGERS ||
                  baggage + application.baggage_count > MAX_BAGGAGE);
              return (
                <li key={application.id}>
                  <label className={`${styles.option} ${checked ? styles.selected : ''}`}>
                    <input
                      type="checkbox"
                      className={styles.checkbox}
                      checked={checked}
                      disabled={pending || wouldExceed}
                      onChange={() => toggle(application.id)}
                    />
                    <span className={styles.optionText}>
                      <span className={styles.name}>
                        {candidateName(candidate)}
                        {application.passengers === 2 && <span className={styles.plus}> +1</span>}
                      </span>
                      <span className={styles.caption}>{candidateCaption(application)}</span>
                      <span className={styles.caption}>
                        {application.transfer_id === transfer?.id
                          ? 'В этом трансфере'
                          : APPLICATION_STATUS_LABEL[application.status]}
                      </span>
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
        )}

        {mutationError && (
          <p className={styles.error} role="alert">
            {mutationError.message}
          </p>
        )}
        {!isNew && tooFew && !overCapacity && (
          <p className={styles.caption}>
            Для сохранения нужно минимум две заявки. Чтобы убрать всех, расформируйте трансфер.
          </p>
        )}
      </div>
      <div className={styles.footer}>
        <Button onClick={submit} disabled={pending || tooFew || overCapacity}>
          {isNew ? 'Собрать трансфер' : 'Сохранить состав'}
        </Button>
        {!isNew && transfer && (
          <Button
            variant="danger"
            onClick={() => {
              save.reset();
              setConfirmDissolve(true);
            }}
            disabled={pending}
          >
            Расформировать трансфер
          </Button>
        )}
      </div>
    </Screen>
  );
}
