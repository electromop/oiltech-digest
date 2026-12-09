import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ConfirmHost, askConfirm } from "./confirm";

// Окно подтверждения платформы: рабочая ветка askConfirm под ConfirmHost (без него экраны в тестах идут запасным окном
// браузера, поэтому здесь отдельно).

describe("окно подтверждения платформы", () => {
  it("«Да» отвечает true, «Отмена» false; второе окно закрывает первое отказом", async () => {
    render(<ConfirmHost />);
    const first = askConfirm("Отвязать Telegram?", "Отвязать");
    expect(await screen.findByText("Отвязать Telegram?")).toBeInTheDocument();
    const second = askConfirm("Удалить общество?");
    await expect(first).resolves.toBe(false);
    fireEvent.click(await screen.findByRole("button", { name: "Да" }));
    await expect(second).resolves.toBe(true);
    const third = askConfirm("Снять отметку?");
    fireEvent.click(await screen.findByRole("button", { name: "Отмена" }));
    await expect(third).resolves.toBe(false);
    await waitFor(() => expect(screen.queryByText("Снять отметку?")).toBeNull());
  });
});
