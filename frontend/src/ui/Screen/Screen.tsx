import type { ReactNode } from 'react';
import { BackLink } from '../BackLink/BackLink';
import styles from './Screen.module.css';

interface Props {
  children: ReactNode;
  /** Содержимое по центру экрана по вертикали (подтверждения, ошибки). */
  center?: boolean;
  /** Обработчик «назад»: показывает ссылку в левом верхнем углу. */
  onBack?: () => void;
}

export function Screen({ children, center = false, onBack }: Props) {
  return (
    <main className={`${styles.screen} ${center ? styles.center : ''}`}>
      {onBack && (
        <div className={styles.backWrap}>
          <BackLink onClick={onBack} />
        </div>
      )}
      {children}
    </main>
  );
}
