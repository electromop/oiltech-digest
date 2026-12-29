// Обновить не вышло, а данные на экране уже есть: строка говорит, что они прежние, и даёт повторить.

export function Stale({ what, onRetry }: { what: string; onRetry: () => void }) {
  return (
    <p className="fdNotice" role="alert">
      Не удалось обновить {what}, на экране прежние. <button type="button" className="fdLink" onClick={onRetry}>Повторить</button>
    </p>
  );
}
