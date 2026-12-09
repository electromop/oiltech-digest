import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { SkeletonList } from "../features/shared/Skeleton";

// Состояния экрана кабинета: загрузка (заготовки строк, через 10 с «Связь медленная» и «Повторить»), нет связи
// («Повторить»), пусто (что делать дальше). У каждого состояния своё действие.

const SLOW_MS = 10_000;

export function LoadingState({ label, onRetry }: { label: string; onRetry: () => void }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setSlow(true), SLOW_MS);
    return () => window.clearTimeout(timer);
  }, []);
  return (
    <div className="cabinetState">
      <SkeletonList rows={4} label={label} />
      {slow ? (
        <div className="cabinetStateText" role="status">
          <span>Связь медленная, данные ещё идут.</span>
          <button type="button" className="ghostButton compactButton" onClick={onRetry}>Повторить</button>
        </div>
      ) : null}
    </div>
  );
}

// Ошибка загрузки: нет связи (проверить интернет) или ошибка на платформе (повторить позже). «Пусто» здесь не
// показывается: пустой список и несостоявшаяся загрузка для человека разные вещи.
export function ErrorState({ what, offline, onRetry }: { what: string; offline: boolean; onRetry: () => void }) {
  return (
    <div className="cabinetState cabinetStateText" role="alert">
      <span>
        {offline
          ? `Нет связи с платформой: ${what} не загрузились. Проверьте интернет.`
          : `Не удалось загрузить ${what}: ошибка на платформе. Попробуйте ещё раз.`}
      </span>
      <button type="button" className="primaryButton" onClick={onRetry}>Повторить</button>
    </div>
  );
}

export function OfflineState({ what, onRetry }: { what: string; onRetry: () => void }) {
  return <ErrorState what={what} offline onRetry={onRetry} />;
}

export type LoadFailure = "offline" | "server" | null;

export function failureOf(error: unknown): LoadFailure {
  return isOffline(error) ? "offline" : "server";
}

export function EmptyState({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="cabinetState cabinetStateText">
      <span>{children}</span>
      {action}
    </div>
  );
}

// Сбой сети или сервера (не отказ по делу): fetch падает TypeError, сервер недоступен 502-504.
export function isOffline(error: unknown): boolean {
  if (error instanceof TypeError) return true;
  const status = (error as { status?: number } | null)?.status;
  return status === 502 || status === 503 || status === 504;
}
