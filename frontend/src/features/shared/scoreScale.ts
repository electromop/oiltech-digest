// Цвет балла: одна шкала у «Бизнес-сигналов» и «Технологического радара», согласована с
// backend score_label (pipeline.py: пороги 80/65/40): «Высокая»/«Выше средней» (>=65) →
// зелёный, «Средняя» (>=40) → оранжевый, «Низкая» (<40) → красный, нет оценки → серый.
// Пороги балла (как у сервера): 80 и выше сильный, 65 полезный, 40 наблюдать, ниже слабый.
export const SCORE_THRESHOLDS = { strong: 80, useful: 65, watch: 40 } as const;

export function scoreClass(score: number) {
  if (!score) return "muted";
  if (score >= SCORE_THRESHOLDS.useful) return "ok";
  if (score >= SCORE_THRESHOLDS.watch) return "warn";
  return "bad";
}

// Ступень балла словом словаря по тем же порогам: для прежнего балла без ступени второго вызова.
export function scoreStepWord(score: number): string {
  if (score >= SCORE_THRESHOLDS.strong) return "сильный";
  if (score >= SCORE_THRESHOLDS.useful) return "полезный";
  if (score >= SCORE_THRESHOLDS.watch) return "наблюдать";
  return "слабый";
}

// Словесную оценку (score_label) красим в тот же тон, что и число, чтобы метка и
// оценка совпадали по цвету.
export function ratingClass(rating: string | null | undefined) {
  switch ((rating || "").trim()) {
    case "Высокая":
    case "Выше средней":
    // Ступени балла второго вызова «Карточки» (#132): те же пороги 80/65/40 по умолчанию.
    case "Сильный":
    case "Полезный":
      return "ok";
    case "Средняя":
    case "Наблюдать":
      return "warn";
    case "Низкая":
    case "Слабый":
      return "bad";
    default:
      return "muted";
  }
}
