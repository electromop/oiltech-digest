import { useEffect, useRef, useState } from "react";
import { getSignalSummary, listSignals } from "../../api/signals";
import type { SignalFilters, SignalSort, SignalSummary } from "../../api/signals";
import type { Signal } from "../../api/types";

// Данные витрины: сводка месяца с сервера (плашки, группы тем с числом и средним баллом, месяцы) и карточки раскрытых
// групп: каждая группа догружает свои карточки сама, выборкой с фильтром темы, страницами «Показать ещё».

// Карточек группы за один запрос; больше сервер не отдаёт (/api/signals, limit ≤ 200).
export const GROUP_PAGE_SIZE = 50;
const MAX_PAGE = 200;
// Задержка запроса при смене фильтров: не на каждую букву поиска.
const SEARCH_DELAY_MS = 400;

export type GroupState = { rows: Signal[]; loading: boolean };

type Options = {
  filters: SignalFilters;
  sort: SignalSort;
  evidenceLimit: number;
  onError: (error: unknown, fallback: string) => void;
  loadError: string;
};

export function useShowcaseData({ filters, sort, evidenceLimit, onError, loadError }: Options) {
  const [summary, setSummary] = useState<SignalSummary | null>(null);
  const [groups, setGroups] = useState<Record<string, GroupState>>({});
  // Первый ответ ещё не пришёл: вместо списка «Загружаем».
  const [loaded, setLoaded] = useState(false);
  const [searching, setSearching] = useState(true);
  // Номер выборки: ответ устаревшей выборки не применяется (быстрая смена фильтров).
  const generation = useRef(0);
  const timer = useRef<number | undefined>(undefined);
  const first = useRef(true);
  // Нынешняя выборка для продолжений после await: замыкание нажатия помнит прежние фильтры.
  const latest = useRef({ filters, sort, groups });
  useEffect(() => {
    latest.current = { filters, sort, groups };
  });

  function fetchSummary(seq: number) {
    return getSignalSummary(latest.current.filters).then((counts) => {
      if (seq === generation.current) setSummary(counts);
    });
  }

  function start(delay: number, keep: Record<string, number> = {}) {
    window.clearTimeout(timer.current);
    const seq = ++generation.current;
    setSearching(true);
    timer.current = window.setTimeout(() => {
      // Перечитать то, что было раскрыто и догружено: человек не теряет место в списке.
      setGroups({});
      for (const [theme, size] of Object.entries(keep)) void loadGroup(theme, { size, seq });
      fetchSummary(seq)
        .catch((error) => {
          if (seq === generation.current) onError(error, loadError);
        })
        .finally(() => {
          if (seq !== generation.current) return;
          setSearching(false);
          setLoaded(true);
        });
    }, delay);
  }

  // Фильтры применяются сразу: любая смена: новая выборка с сервера.
  useEffect(() => {
    const delay = first.current ? 0 : SEARCH_DELAY_MS;
    first.current = false;
    start(delay);
  }, [filters, sort]);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  async function loadGroup(theme: string, options: { more?: boolean; size?: number; seq?: number } = {}) {
    const seq = options.seq ?? generation.current;
    const current = latest.current.groups[theme];
    const offset = options.more ? current?.rows.length ?? 0 : 0;
    setGroups((state) => ({ ...state, [theme]: { rows: options.more ? state[theme]?.rows ?? [] : [], loading: true } }));
    try {
      const rows = await listSignals({
        ...latest.current.filters,
        theme,
        sort: latest.current.sort,
        limit: Math.min(MAX_PAGE, options.size ?? GROUP_PAGE_SIZE),
        offset,
        evidenceLimit,
      });
      if (seq !== generation.current) return;
      setGroups((state) => {
        const before = options.more ? state[theme]?.rows ?? [] : [];
        // Между страницами могла добавиться карточка: повтор не рисуем дважды.
        const known = new Set(before.map((item) => item.id));
        return { ...state, [theme]: { rows: [...before, ...rows.filter((item) => !known.has(item.id))], loading: false } };
      });
    } catch (error) {
      if (seq !== generation.current) return;
      setGroups((state) => ({ ...state, [theme]: { rows: state[theme]?.rows ?? [], loading: false } }));
      onError(error, "Не удалось загрузить сигналы темы");
    }
  }

  // Перечитать сводку и раскрытые группы на той же глубине (после склейки, возврата, смены категории).
  function reload() {
    const keep: Record<string, number> = {};
    for (const [theme, state] of Object.entries(latest.current.groups)) {
      keep[theme] = Math.max(GROUP_PAGE_SIZE, state.rows.length);
    }
    start(0, keep);
  }

  // Плашки после «В дайджест» и оценки; сбой тихий: плашки остаются прежними.
  function refreshSummary() {
    fetchSummary(generation.current).catch(() => undefined);
  }

  function patchCard(signalId: number, patch: (card: Signal) => Signal) {
    setGroups((state) => Object.fromEntries(Object.entries(state).map(([theme, group]) => [
      theme, { ...group, rows: group.rows.map((card) => (card.id === signalId ? patch(card) : card)) },
    ])));
  }

  function dropCard(signalId: number) {
    setGroups((state) => Object.fromEntries(Object.entries(state).map(([theme, group]) => [
      theme, { ...group, rows: group.rows.filter((card) => card.id !== signalId) },
    ])));
  }

  return { summary, groups, loaded, searching, loadGroup, reload, refreshSummary, patchCard, dropCard };
}
