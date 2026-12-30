import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { AreaMap } from "./AreaMap";
import { EVENTS } from "./eventFixtures";
import { layTowns } from "./mapTowns";

// Движение карты: подсказки возвращаются после колеса, а подписи при перетаскивании едут готовыми.

vi.mock("./mapTowns", async (original) => {
  const real = await original<typeof import("./mapTowns")>();
  return { ...real, layTowns: vi.fn(real.layTowns) };
});

// Событий указателя в среде тестов нет: без них у нажатия не было бы координат.
beforeAll(() => { vi.stubGlobal("PointerEvent", class extends MouseEvent {}); });
afterAll(() => vi.unstubAllGlobals());
afterEach(() => vi.useRealTimers());

const home = EVENTS.filter((e) => e.country === "Россия" && !e.past);
const body = () => screen.getByRole("img", { name: "Карта России по регионам" }).parentElement as HTMLElement;
const spot = () => screen.getByRole("button", { name: /^Москва/ });
const at = () => spot().style.transform.match(/translate\(([-\d.]+)px, ([-\d.]+)px\)/)!.slice(1).map(Number);

function show() {
  render(<AreaMap scope="ru" list={home} height={420} picked={null} onPick={() => undefined} lit={[]} onLit={() => undefined} />);
}

describe("карта", () => {
  it("после колеса движение заканчивается само, и область снова отвечает на наведение", () => {
    vi.useFakeTimers();
    show();
    const [clientX, clientY] = at();
    fireEvent.wheel(body(), { ctrlKey: true, deltaY: -100, clientX, clientY });
    expect(body()).toHaveClass("cvMoving");
    act(() => { vi.advanceTimersByTime(400); });
    expect(body()).not.toHaveClass("cvMoving");
    fireEvent.focus(spot());
    expect(screen.getByRole("tooltip")).toBeInTheDocument();
  });

  it("пока карту тянут, подписи заново не раскладываются, а едут вместе с ней", () => {
    show();
    fireEvent.click(screen.getByRole("button", { name: "Приблизить" }));
    const [[before], laid] = [at(), vi.mocked(layTowns).mock.calls.length];
    fireEvent.pointerDown(body(), { clientX: 300, clientY: 200, button: 0 });
    for (const x of [290, 280, 270, 260]) fireEvent.pointerMove(body(), { clientX: x, clientY: 200 });
    expect(at()[0]).toBeCloseTo(before - 40, 0);
    expect(vi.mocked(layTowns).mock.calls).toHaveLength(laid);
    fireEvent.pointerUp(body());
    expect(vi.mocked(layTowns).mock.calls.length).toBeGreaterThan(laid);
    expect(at()[0]).toBeCloseTo(before - 40, 0);
  });
});
