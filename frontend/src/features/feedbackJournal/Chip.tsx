import type { ReactNode } from "react";
import { Icon, type IconName } from "./icons";

// Тон состояния: цвета тона задают стили (fdTone-*).
export type Tone = "ok" | "warn" | "bad" | "info" | "muted";

export function Chip({ tone, icon, children }: { tone: Tone; icon?: IconName; children: ReactNode }) {
  return <span className={`fdChip fdTone-${tone}`}>{icon ? <Icon name={icon} size={14} /> : null}{children}</span>;
}
