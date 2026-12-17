import { ArrowRight, MessageCircle } from 'lucide-react';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router';
import { useAdminTransfers, useEvent, useMarkAdminTransferDeparted } from '../../api/hooks';
import type { Event, Transfer } from '../../api/types';
import { isTelegramChatUrl, openExternal } from '../../lib/links';
import { useBack, useReplace } from '../../lib/useBack';
import { Button } from '../../ui/Button/Button';
import { ConfirmScreen } from '../../ui/ConfirmScreen/ConfirmScreen';
import { EmptyState } from '../../ui/EmptyState/EmptyState';
import { FellowList } from '../../ui/FellowList/FellowList';
import { Icon } from '../../ui/Icon/Icon';
import { Screen } from '../../ui/Screen/Screen';
import { ScreenHeader } from '../../ui/ScreenHeader/ScreenHeader';
import { SectionHeader } from '../../ui/SectionHeader/SectionHeader';
import { Skeleton } from '../../ui/Skeleton/Skeleton';
import {
  adminMemberCaption,
  transferNumbers,
  transferState,
  type TransferState,
} from '../AdminHub/admin';
import { EventErrorScreen, NotAdminScreen } from '../ErrorScreen/EventErrorScreen';
import { AdminBackButton } from '../AdminHub/AdminBackButton';
import styles from './TransferDetails.module.css';

const STATE: Record<TransferState, { title: string; text: string; tone: string | undefined }> = {
  departed: { title: 'Уехали', text: 'Все участники отметили «Уехал»', tone: styles.soft },
  ready: {
    title: 'Готов к заказу такси',
    text: 'Все участники готовы к поездке',
    tone: styles.success,
  },
  gathering: {
    title: 'Собираются',
    text: 'Ждём, пока все отметятся',
    tone: styles.accent,
  },
};

interface TransferBodyProps {
  event: Event;
  transfer: Transfer;
  onEdit: () => void;
  onDepart: () => void;
}

function TransferBody({ event, transfer, onEdit, onDepart }: TransferBodyProps) {
  const state = STATE[transferState(transfer)];
  const chatUrl = event.chat_url;
  const active = transfer.status === 'active';
  return (
    <div className={styles.content}>
      <section className={styles.card} aria-label="Статус трансфера">
        <p className={`${styles.state} ${state.tone ?? ''}`}>
          <span aria-hidden="true">● </span>
          {state.title}
        </p>
        <p className={styles.muted}>{state.text}</p>
      </section>
      <section className={styles.section}>
        <SectionHeader title={`Кто едет · ${transfer.passengers_total}`} />
        <FellowList
          aria-label="Кто едет"
          items={transfer.members.map((member) => {
            const caption = adminMemberCaption(member);
            return {
              id: member.application_id,
              contact: member.contact,
              passengers: member.passengers,
              caption: (
                <>
                  {caption.text}
                  {caption.mark && (
                    <>
                      {' · '}
                      <span className={caption.mark.tone === 'success' ? styles.markSuccess : ''}>
                        {caption.mark.text}
                      </span>
                    </>
                  )}
                </>
              ),
              showContacts: !member.is_me,
            };
          })}
        />
        <p className={styles.muted}>Адрес мероприятия: {event.destination.address}</p>
        {chatUrl && isTelegramChatUrl(chatUrl) && (
          <Button
            variant="secondary"
            icon={<Icon icon={MessageCircle} />}
            onClick={() => openExternal(chatUrl)}
          >
            Открыть общий чат
          </Button>
        )}
      </section>
      {active && (
        <div className={styles.actions}>
          <Button variant="secondary" onClick={onEdit}>
            Изменить состав
          </Button>
          <Button variant="dark" onClick={onDepart}>
            Все уехали
          </Button>
        </div>
      )}
    </div>
  );
}

/** Состав трансфера для организатора `/events/:id/admin/transfers/:tid`. */
export function TransferDetails() {
  const params = useParams();
  const eventId = params.id ?? '';
  const transferId = params.tid ?? '';
  const listPath = `/events/${eventId}/admin?tab=transfers`;
  const back = useBack(listPath);
  const replace = useReplace();
  const navigate = useNavigate();
  const event = useEvent(eventId);
  const isAdmin = event.data?.is_admin === true;
  // Список трансферов — из кэша вкладки или запросом; не админу не запрашиваем.
  const transfers = useAdminTransfers(eventId, { enabled: isAdmin });
  const markDeparted = useMarkAdminTransferDeparted(eventId);
  const [confirmDeparted, setConfirmDeparted] = useState(false);

  if (event.isPending || (isAdmin && transfers.isPending)) {
    return (
      <Screen>
        <div className={styles.content} aria-busy="true">
          <Skeleton height={80} />
          <Skeleton height={68} count={3} />
        </div>
      </Screen>
    );
  }
  if (event.error) {
    return (
      <EventErrorScreen
        error={event.error}
        eventId={eventId}
        onRetry={() => void event.refetch()}
      />
    );
  }
  if (!event.data.is_admin) return <NotAdminScreen eventId={eventId} />;
  if (transfers.error) {
    return (
      <EventErrorScreen
        error={transfers.error}
        eventId={eventId}
        onRetry={() => void transfers.refetch()}
      />
    );
  }

  const list = transfers.data ?? [];
  const transfer = list.find((t) => t.id === transferId);
  const number = transfer ? transferNumbers(list).get(transfer.id) : undefined;

  if (confirmDeparted && transfer) {
    return (
      <ConfirmScreen
        title="Отметить отъезд трансфера?"
        text="Все участники получат отметку «Уехал». Изменить состав после этого нельзя"
        confirmLabel="Да, все уехали"
        pending={markDeparted.isPending}
        error={markDeparted.error?.message}
        onCancel={() => {
          markDeparted.reset();
          setConfirmDeparted(false);
        }}
        onConfirm={() =>
          markDeparted.mutate(transfer.id, { onSuccess: () => setConfirmDeparted(false) })
        }
      />
    );
  }

  return (
    <Screen>
      <ScreenHeader
        eyebrow="Все трансферы"
        onEyebrowClick={back}
        title={number ? `Трансфер ${number}` : 'Трансфер'}
      />
      {transfer ? (
        <TransferBody
          event={event.data}
          transfer={transfer}
          onEdit={() => void navigate(`/events/${eventId}/admin/transfers/${transfer.id}/edit`)}
          onDepart={() => setConfirmDeparted(true)}
        />
      ) : (
        <div className={styles.content}>
          <EmptyState
            title="Трансфер не найден"
            text="Возможно, его расформировали — посмотрите актуальный список"
          />
          <Button arrow={<Icon icon={ArrowRight} />} onClick={() => replace(listPath)}>
            Все трансферы
          </Button>
        </div>
      )}
      <AdminBackButton onClick={() => replace(`/events/${eventId}/admin`)} />
    </Screen>
  );
}
