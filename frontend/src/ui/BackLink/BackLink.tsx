import styles from './BackLink.module.css';

/** Ссылка «Назад» в левом верхнем углу экрана. */
export function BackLink({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" className={styles.back} onClick={onClick}>
      <span aria-hidden="true">‹ </span>
      Назад
    </button>
  );
}
