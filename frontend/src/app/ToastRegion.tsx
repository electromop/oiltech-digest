// Область уведомлений всегда в DOM (role="status"): так чтение с экрана объявляет каждое
// новое сообщение. Ошибка закрывается кнопкой, обычное сообщение уходит само.
export function ToastRegion(props: { toast: { text: string; tone: "default" | "error" } | null; onClose: () => void }) {
  return (
    <div className="toastRegion" role="status" aria-live="polite">
      {props.toast ? (
        <div className={`toastReact ${props.toast.tone === "error" ? "error" : ""}`}>
          <span className="toastText">{props.toast.text}</span>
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
