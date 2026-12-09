import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { InterestPanel } from "./InterestPanel";

// «Интерес» в «Статистике»: ошибка сервера своим состоянием с «Повторить».

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("«Интерес»", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("ошибка сервера: состояние ошибки, «Повторить» перечитывает", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({ detail: "Внутренняя ошибка" }, 500));
    vi.stubGlobal("fetch", fetchMock);
    render(<InterestPanel onError={() => undefined} />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Повторить" }));
    await screen.findByRole("alert");
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
