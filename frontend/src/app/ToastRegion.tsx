import { useEffect, useState } from "react";
import { usePresence } from "../features/signals/usePresence";

type Toast = { text: string; tone: "default" | "error" };

// Область уведомлений всегда в DOM (role="status"): так чтение с экрана объявляет каждое
// новое сообщение. Ошибка закрывается кнопкой, обычное сообщение уходит само; уходя, оно ещё
// видно на время анимации ухода (токен --ot-duration-toast-out).
export function ToastRegion(props: { toast: Toast | null; onClose: () => void }) {
  const [last, setLast] = useState<Toast | null>(props.toast);
  useEffect(() => {
    if (props.toast) setLast(props.toast);
  }, [props.toast]);
  const presence = usePresence(Boolean(props.toast), "--ot-duration-toast-out");
  const toast = props.toast ?? (presence.mounted ? last : null);
  const classes = ["toastReact", toast?.tone === "error" ? "error" : "", props.toast ? "" : "leaving"].filter(Boolean);
  return (
    <div className="toastRegion" role="status" aria-live="polite">
      {toast ? (
        <div className={classes.join(" ")}>
          <span className="toastText">{toast.text}</span>
          <button type="button" className="toastClose" aria-label="Закрыть уведомление" onClick={props.onClose}>
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth={1.6} aria-hidden="true">
              <path d="M4 4l8 8M12 4l-8 8" strokeLinecap="round" />
            </svg>
          </button>
        </div>
      ) : null}
    </div>
  );
}
