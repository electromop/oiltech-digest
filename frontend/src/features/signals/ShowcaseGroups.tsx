import type { ReactNode } from "react";
import type { Signal } from "../../api/types";
import { scoreClass } from "../shared/scoreScale";
import { SkeletonList } from "../shared/Skeleton";
import { SIGNAL_WORDS, pluralWord } from "./signalCardFormat";
import type { GroupState } from "./useShowcaseData";
import { GROUP_PAGE_SIZE } from "./useShowcaseData";

export type ThemeGroup = { theme: string; count: number; avg_score?: number | null };

type Props = {
  themes: ThemeGroup[];
  groups: Record<string, GroupState>;
  isOpen: (theme: string) => boolean;
  onToggle: (theme: string, open: boolean) => void;
  onMore: (theme: string) => void;
  // Новая выборка в пути: «Показать ещё» недоступна, страница легла бы к прежнему списку.
  busy: boolean;
  renderCard: (signal: Signal) => ReactNode;
};

// Группы тем витрины: шапка с числом сигналов и средним баллом за выбранный месяц (с сервера, а не по загруженному);
// раскрытая группа показывает свои карточки по выбранному порядку и догружает следующие «Показать ещё».
export function ShowcaseGroups({ themes, groups, isOpen, onToggle, onMore, busy, renderCard }: Props) {
  return (
    <div className="articleGroupsStack">
      {themes.map((item) => {
        const open = isOpen(item.theme);
        const state = groups[item.theme];
        const rows = state?.rows ?? [];
        const remaining = Math.max(0, item.count - rows.length);
        return (
          <section className="articleGroupCard" key={item.theme}>
            <button
              type="button"
              className={open ? "articleGroupHead articleGroupToggle open" : "articleGroupHead articleGroupToggle"}
              onClick={() => onToggle(item.theme, open)}
              aria-expanded={open}
              aria-label={`${open ? "Свернуть" : "Раскрыть"} группу ${item.theme}`}
            >
              <span className="articleGroupHeadMain">
                <svg className="groupChevron" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
                  <path d="M4 6.5 8 10l4-3.5" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
                <span className="showcaseGroupTheme">{item.theme}</span>
              </span>
              <span className="articleGroupHeadMeta">
                <span className="metaText">
                  {item.count} {pluralWord(item.count, ...SIGNAL_WORDS)}
                  {item.avg_score != null ? " · средний балл" : ""}
                </span>
                {item.avg_score != null ? (
                  <span className={`miniPill ${scoreClass(item.avg_score)}`}>{item.avg_score}</span>
                ) : null}
              </span>
            </button>
            {open ? (
              <div className="articleRows revealIn">
                {rows.map((signal) => renderCard(signal))}
                {state?.loading && !rows.length ? <SkeletonList rows={2} label={`Загружаем сигналы темы ${item.theme}`} /> : null}
                {state?.failed && !rows.length ? (
                  <div className="emptyState" role="status">Не удалось загрузить сигналы темы. Нажмите «Обновить».</div>
                ) : null}
                {remaining > 0 && rows.length ? (
                  <div className="showMoreWrap">
                    <button type="button" className="ghostButton" disabled={busy || state?.loading || state?.stale || state?.failed} onClick={() => onMore(item.theme)}>
                      {state?.loading
                        ? "Загружаем…"
                        : `Показать ещё ${Math.min(GROUP_PAGE_SIZE, remaining)} (осталось ${remaining})`}
                    </button>
                  </div>
                ) : null}
              </div>
            ) : null}
          </section>
        );
      })}
    </div>
  );
}
