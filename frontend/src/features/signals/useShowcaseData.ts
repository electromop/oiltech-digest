import { useEffect, useRef, useState } from "react";
import { getSignalSummary, listSignals } from "../../api/signals";
import type { SignalFilters, SignalSort, SignalSummary } from "../../api/signals";
import type { Signal } from "../../api/types";
import { ApiError } from "../../api/client";
import { failureOf, type LoadFailure } from "../../cabinet/ScreenState";

// Данные витрины: сводка месяца с сервера (плашки, группы тем с числом и средним баллом, месяцы) и карточки раскрытых
// групп: каждая группа догружает свои карточки сама, выборкой с фильтром темы, страницами «Показать ещё».

// Карточек группы за один запрос; больше сервер не отдаёт (/api/signals, limit ≤ 200).
export const GROUP_PAGE_SIZE = 50;
const MAX_PAGE = 200;
// Задержка запроса при смене фильтров: не на каждую букву поиска.
const SEARCH_DELAY_MS = 400;

// stale: выборка сменилась, карточки прежней видны, пока группа не перечитана; depth: перечитать на той же глубине.
// loaded: сколько карточек группа загрузила (убранная с экрана карточка его не уменьшает).
// failed: загрузка группы не удалась; карточек прежней выборки она не показывает, «Обновить» загрузит её заново.
export type GroupState = {
  rows: Signal[]; loading: boolean; stale?: boolean; depth?: number; loaded?: number; failed?: boolean;
};

type Options = {
  filters: SignalFilters;
  sort: SignalSort;
  evidenceLimit: number;
  onError: (error: unknown, fallback: string) => void;
  loadError: string;
};

export function useShowcaseData({ filters, sort, evidenceLimit, onError, loadError }: Options) {
  const [summary, setSummary] = useState<SignalSummary | null>(null);
  // Сводка не загрузилась, а прежней нет: вместо «карточек нет» экран показывает ошибку с «Повторить».
  const [failure, setFailure] = useState<LoadFailure>(null);
  const hasSummary = useRef(false);
  const [groups, setGroups] = useState<Record<string, GroupState>>({});
  // Первый ответ ещё не пришёл: вместо списка «Загружаем».
  const [loaded, setLoaded] = useState(false);
  const [searching, setSearching] = useState(true);
  // Номер выборки: ответ устаревшей выборки не применяется (быстрая смена фильтров).
  const generation = useRef(0);
  const timer = useRef<number | undefined>(undefined);
  const first = useRef(true);
  // Выборка или страница группы в пути: отметка, легшая в это время, перечитывает выборку (ответ собран до неё).
  const selecting = useRef(false);
  const inflight = useRef(0);
  // Нынешняя выборка для продолжений после await: замыкание нажатия помнит прежние фильтры.
  const latest = useRef({ filters, sort, groups });
  useEffect(() => {
    latest.current = { filters, sort, groups };
  });

  // Номер запроса сводки: ответ, пришедший позже более свежего (два быстрых нажатия «В дайджест»), не применяется.
  const summarySeq = useRef(0);

  function fetchSummary(seq: number) {
    const own = ++summarySeq.current;
    return getSignalSummary(latest.current.filters).then((counts) => {
      if (seq === generation.current && own === summarySeq.current) {
        hasSummary.current = true;
        setFailure(null);
        setSummary(counts);
      }
    });
  }

  function start(delay: number, keepDepth = false) {
    window.clearTimeout(timer.current);
    const seq = ++generation.current;
    selecting.current = true;
    setSearching(true);
    timer.current = window.setTimeout(() => {
      // Карточки прежней выборки видны, пока раскрытые группы не перечитаны (экран их перечитает сам); после склейки и
      // возврата на той же глубине: человек не теряет место в списке.
      setGroups((state) => Object.fromEntries(Object.entries(state).map(([theme, group]) => [
        theme, { ...group, loading: false, stale: true, depth: keepDepth ? group.loaded ?? group.rows.length : 0 },
      ])));
      fetchSummary(seq)
        .catch((error) => {
          if (seq !== generation.current) return;
          // Нет прежней сводки: ошибка на месте списка; есть: она остаётся, ошибка всплывающим сообщением.
          if (!hasSummary.current && !(error instanceof ApiError && error.status === 401)) setFailure(failureOf(error));
          else onError(error, loadError);
        })
        .finally(() => {
          if (seq !== generation.current) return;
          selecting.current = false;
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

  async function loadGroup(theme: string, options: { more?: boolean } = {}) {
    const seq = generation.current;
    const current = latest.current.groups[theme];
    const offset = options.more ? current?.rows.length ?? 0 : 0;
    const size = options.more ? GROUP_PAGE_SIZE : Math.max(GROUP_PAGE_SIZE, current?.depth ?? 0);
    setGroups((state) => ({ ...state, [theme]: { rows: state[theme]?.rows ?? [], loading: true, stale: state[theme]?.stale } }));
    inflight.current += 1;
    try {
      const rows = await listSignals({
        ...latest.current.filters,
        theme,
        sort: latest.current.sort,
        limit: Math.min(MAX_PAGE, size),
        offset,
        evidenceLimit,
      });
      if (seq !== generation.current) return;
      setGroups((state) => {
        const before = options.more ? state[theme]?.rows ?? [] : [];
        // Между страницами могла добавиться карточка: повтор не рисуем дважды.
        const known = new Set(before.map((item) => item.id));
        const next = [...before, ...rows.filter((item) => !known.has(item.id))];
        return { ...state, [theme]: { rows: next, loading: false, loaded: (options.more ? offset : 0) + rows.length } };
      });
    } catch (error) {
      if (seq !== generation.current) return;
      // Карточки прежней выборки не выдаются за текущие: группа пустая до «Обновить».
      setGroups((state) => ({ ...state, [theme]: { rows: options.more ? state[theme]?.rows ?? [] : [], loading: false, failed: true } }));
      onError(error, "Не удалось загрузить сигналы темы");
    } finally {
      inflight.current -= 1;
    }
  }

  // Новая выборка или страница группы в пути: её ответ собран до только что легшей отметки.
  function busy() {
    return selecting.current || inflight.current > 0;
  }

  // Перечитать сводку и раскрытые группы на той же глубине (после склейки, возврата, смены категории).
  function reload() {
    start(0, true);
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

  return { summary, failure, groups, loaded, searching, busy, loadGroup, reload, refreshSummary, patchCard, dropCard };
}
