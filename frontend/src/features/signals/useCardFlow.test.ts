import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useCardFlow } from "./useCardFlow";

// Карточка, которую открыли из другого раздела («Конференции»): когда раздел возвращается сам, а когда человек остаётся в ленте.

function flow() {
  const closed = vi.fn();
  const dropped = vi.fn();
  const { result } = renderHook(() => useCardFlow({ summary: null, groups: {}, dropCard: dropped, narrow: true, unrated: false, openCard: 5,
    onCardClosed: closed, botUsername: null, showToast: () => undefined }));
  return { result, closed, dropped };
}

describe("карточка из другого раздела", () => {
  it("отметка увела карточку из ленты: возврат в раздел, а не пустая лента", () => {
    const { result, closed, dropped } = flow();
    act(() => result.current.dropCard(7));
    expect(closed).not.toHaveBeenCalled();
    act(() => result.current.dropCard(5));
    expect(dropped.mock.calls).toEqual([[7], [5]]);
    expect(closed).toHaveBeenCalledTimes(1);
  });

  it("человек пошёл дальше по ленте: сворачивание карточки в раздел не возвращает", () => {
    const { result, closed } = flow();
    act(() => result.current.toggleExpanded(5));
    act(() => result.current.stay());
    act(() => result.current.toggleExpanded(5));
    expect(closed).not.toHaveBeenCalled();
  });
});
