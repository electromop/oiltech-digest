import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SocietiesPage } from "./SocietiesPage";

// «Общества» (администратор): ошибка сервера своим состоянием с «Повторить», а не пустым списком.

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("«Общества»", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("ошибка сервера: «Повторить» перечитывает список", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json({ detail: "Внутренняя ошибка" }, 500))
      .mockResolvedValueOnce(json({ ok: true, societies: [{ id: 1, name: "Общество Север", members: 3 }] }));
    vi.stubGlobal("fetch", fetchMock);
    render(<SocietiesPage onUnauthorized={() => undefined} showToast={() => undefined} />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Повторить" }));
    expect(await screen.findByDisplayValue("Общество Север")).toBeInTheDocument();
  });
});
