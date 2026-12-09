import type { ScreenId } from "./screens";

// Значки меню сайта.
export function MenuIcon(props: { open: boolean }) {
  return (
    <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth={1.6} aria-hidden="true">
      {props.open ? (
        <path d="M5 5l10 10M15 5L5 15" strokeLinecap="round" />
      ) : (
        <path d="M3 5.5h14M3 10h14M3 14.5h14" strokeLinecap="round" />
      )}
    </svg>
  );
}

export function UtilityIcon(props: { kind: "toggle" | "logout"; collapsed: boolean }) {
  const common = { width: 16, height: 16, viewBox: "0 0 16 16", fill: "none", stroke: "currentColor", strokeWidth: 1.7, "aria-hidden": true };

  if (props.kind === "toggle") {
    return (
      <svg
        {...common}
        style={{ transform: props.collapsed ? "rotate(180deg)" : "none", transition: "transform 220ms ease" }}
      >
        <path d="M10.5 3.5 5.5 8l5 4.5" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  }

  return (
    <svg {...common}>
      <path d="M6 3.5H4.8A1.8 1.8 0 0 0 3 5.3v5.4a1.8 1.8 0 0 0 1.8 1.8H6" strokeLinecap="round" />
      <path d="M8.2 5.2 11 8l-2.8 2.8M11 8H6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function ScreenIcon(props: { screenId: ScreenId }) {
  const common = { width: 16, height: 16, viewBox: "0 0 16 16", fill: "none", stroke: "currentColor", strokeWidth: 1.6, "aria-hidden": true };

  if (props.screenId === "business-feed") {
    // Карточки событий стопкой: одна карточка: несколько публикаций.
    return (
      <svg {...common}>
        <rect x="2.5" y="4.5" width="9" height="9" rx="1.8" />
        <path d="M5 2.5h6.7a1.8 1.8 0 0 1 1.8 1.8V11M5 8h4M5 10.5h3" />
      </svg>
    );
  }

  if (props.screenId === "digest") {
    return (
      <svg {...common}>
        <path d="M8 2.5 9.2 5l2.8.3-2 2 .5 2.7L8 8.7 5.5 10l.5-2.7-2-2L6.8 5 8 2.5Z" />
      </svg>
    );
  }

  if (props.screenId === "sources") {
    return (
      <svg {...common}>
        <path d="M3 4.5h10M3 8h10M3 11.5h6" />
        <circle cx="11.5" cy="11.5" r="2" />
      </svg>
    );
  }

  if (props.screenId === "documents" || props.screenId === "colleague-materials") {
    return (
      <svg {...common}>
        <path d="M4 2.5h5l3 3v8H4z" strokeLinejoin="round" />
        <path d="M9 2.5v3h3M6 8h4M6 10.5h4" />
      </svg>
    );
  }

  if (props.screenId === "scoring") {
    return (
      <svg {...common}>
        <path d="M3 12.5 6.2 8.5l2.2 2.2L13 5.5" />
        <path d="M10.5 5.5H13v2.5" />
      </svg>
    );
  }

  if (props.screenId === "feedback-journal") {
    // Облачко реплики со строками журнала.
    return (
      <svg {...common}>
        <path d="M3 3.5h10v7H7.5L4.5 13v-2.5H3z" strokeLinejoin="round" />
        <path d="M5.5 6h5M5.5 8h3" />
      </svg>
    );
  }

  if (props.screenId === "exchange-journal") {
    // Две стрелки навстречу: пакеты уходят потребителю.
    return (
      <svg {...common}>
        <path d="M3 5.5h9M9.5 3l2.5 2.5L9.5 8" />
        <path d="M13 10.5H4M6.5 8 4 10.5 6.5 13" />
      </svg>
    );
  }

  if (props.screenId === "company-description") {
    // Лист с текстом.
    return (
      <svg {...common}>
        <rect x="3.5" y="2.5" width="9" height="11" rx="1" />
        <path d="M5.5 5.5h5M5.5 8h5M5.5 10.5h3" />
      </svg>
    );
  }

  if (props.screenId === "company-parents") {
    // Мать сверху, две дочки снизу.
    return (
      <svg {...common}>
        <rect x="5.5" y="2.5" width="5" height="3.5" rx="1" />
        <rect x="2.5" y="10" width="4.5" height="3.5" rx="1" />
        <rect x="9" y="10" width="4.5" height="3.5" rx="1" />
        <path d="M8 6v2H4.8V10M8 8h3.2V10" />
      </svg>
    );
  }

  if (props.screenId === "users") {
    return (
      <svg {...common}>
        <circle cx="6" cy="6" r="2.3" />
        <path d="M2.5 13c0-2.2 1.6-3.4 3.5-3.4s3.5 1.2 3.5 3.4" />
        <path d="M10.5 5.4c1.3 0 2.2 1 2.2 2.2s-.9 2.1-2.2 2.1" />
        <path d="M11.4 9.9c1.4.2 2.3 1.3 2.3 3.1" />
      </svg>
    );
  }

  return (
    <svg {...common}>
      <path d="M3 4.5h10M3 8h7M3 11.5h5" />
      <path d="M11 9.5h2.5V12H11z" />
    </svg>
  );
}
