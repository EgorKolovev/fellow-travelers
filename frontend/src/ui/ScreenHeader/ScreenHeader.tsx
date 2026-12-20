import { ProgressBar } from '../ProgressBar/ProgressBar';
import styles from './ScreenHeader.module.css';

interface Props {
  title: string;
  subtitle?: string;
  /** Номер шага и общее число шагов; без них прогресс не показывается. */
  step?: { current: number; total: number };
  /** Надпись над заголовком: с onBack — ссылка на экран возврата. */
  eyebrow?: string;
  /** Обработчик «назад»: надпись eyebrow становится ссылкой «‹ …». */
  onBack?: () => void;
}

export function ScreenHeader({ title, subtitle, step, eyebrow, onBack }: Props) {
  const label = step ? `Шаг ${step.current} из ${step.total}` : eyebrow;
  const back =
    onBack && eyebrow ? (
      <button type="button" className={styles.eyebrowButton} onClick={onBack}>
        <span aria-hidden="true">‹ </span>
        {eyebrow}
      </button>
    ) : null;
  return (
    <header className={styles.header}>
      {step && (
        <div className={styles.top}>
          {back}
          <ProgressBar total={step.total} current={step.current} />
        </div>
      )}
      <div className={styles.text}>
        {step ? (
          <p className={styles.step}>{label}</p>
        ) : (
          (back ?? (eyebrow && <p className={styles.step}>{eyebrow}</p>))
        )}
        <h1 className={styles.title}>{title}</h1>
        {subtitle && <p className={styles.subtitle}>{subtitle}</p>}
      </div>
    </header>
  );
}
