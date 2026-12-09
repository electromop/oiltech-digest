import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ConfirmHost, askConfirm } from "./confirm";

// Окно подтверждения платформы: рабочая ветка askConfirm под ConfirmHost (без него экраны в тестах идут запасным окном
// браузера, поэтому здесь отдельно).

describe("окно подтверждения платформы", () => {
  it("заголовок называет действие, кнопка глаголом; подтверждение true, «Отмена» false; второе окно закрывает первое", async () => {
    render(<ConfirmHost />);
    const first = askConfirm("Кабинет откроется снова после новой связки.", { title: "Отвязать Telegram?", confirm: "Отвязать" });
    expect(await screen.findByRole("heading", { name: "Отвязать Telegram?" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Отвязать" })).toBeInTheDocument();
    const second = askConfirm("У людей с этим обществом оно станет пустым.", { title: "Убрать общество?", confirm: "Убрать" });
    await expect(first).resolves.toBe(false);
    fireEvent.click(await screen.findByRole("button", { name: "Убрать" }));
    await expect(second).resolves.toBe(true);
    const third = askConfirm("Отметка уйдёт из выпуска.", { title: "Снять отметку?", confirm: "Снять" });
    fireEvent.click(await screen.findByRole("button", { name: "Отмена" }));
    await expect(third).resolves.toBe(false);
    await waitFor(() => expect(screen.queryByText("Отметка уйдёт из выпуска.")).toBeNull());
  });
});
