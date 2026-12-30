import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { EVENTS, event } from "./eventFixtures";
import { json, serve } from "./eventsTestServer";
import { IndustryEventsPage } from "./IndustryEventsPage";

// Экран «Конференции»: две карты, месяцы полосками, сигналы прошедших, «Мои» и правка администратором.

async function open(props: Partial<Parameters<typeof IndustryEventsPage>[0]> = {}) {
  const toast = vi.fn();
  const signedOut = vi.fn();
  render(<IndustryEventsPage email="anna@example.test" onUnauthorized={signedOut} showToast={toast} {...props} />);
  return { toast, signedOut };
}

const tab = (name: RegExp) => screen.getByRole("tab", { name });
const months = () => screen.queryAllByRole("heading", { level: 3 }).map((one) => one.textContent)
  .filter((text) => /\d{4}$|не объявлена/.test(text ?? ""));
// Полоска месяца: у кнопки месяца на ленте то же имя, но раскрывается полоска.
const month = (name: RegExp) => screen.getAllByRole("button", { name }).find((one) => one.hasAttribute("aria-expanded"))!;
const loaded = () => screen.findByRole("tab", { name: /^Впереди/ });
const card = (name: string) => screen.getByRole("heading", { level: 4, name }).closest("li") as HTMLElement;
const field = (row: HTMLElement, label: string) => within(row).getByText(label).nextElementSibling?.textContent;

afterEach(() => vi.unstubAllGlobals());

describe("«Конференции»", () => {
  it("первой открыта Россия, предстоящие идут по дате начала, месяцы свёрнуты", async () => {
    serve();
    await open();
    expect(await screen.findByRole("tab", { name: "Впереди 5" })).toHaveAttribute("aria-selected", "true");
    expect(months()).toEqual(["Март 2027", "Апрель 2027", "Сентябрь 2027", "Дата не объявлена"]);
    expect(screen.queryAllByRole("heading", { level: 4 })).toHaveLength(0);
    expect(month(/^Март 2027/)).toHaveTextContent("30 мар - 2 апр Южный форум");
    expect(screen.getByRole("button", { name: /Открыть карту «Мир», 1 мероприятие/ })).toBeInTheDocument();
  });

  it("прошедшие идут новыми вперёд", async () => {
    serve({ events: [event(1, { name: "Сентябрьский форум 2026", starts_on: "2026-09-08", ends_on: "2026-09-10", past: true }),
      event(2, { name: "Ноябрьский форум 2026", starts_on: "2026-11-10", ends_on: "2026-11-12", past: true })] });
    await open();
    fireEvent.click(await screen.findByRole("tab", { name: "Прошли 2" }));
    expect(months()).toEqual(["Ноябрь 2026", "Сентябрь 2026"]);
  });

  it("поля мероприятия подписаны, чего нет на сайте, помечено", async () => {
    serve();
    await open();
    await loaded();
    fireEvent.click(month(/^Март 2027/));
    const row = card("Южный форум 2027");
    expect(field(row, "Название")).toBe("Южный форум 2027");
    expect(field(row, "Город")).toBe("Геленджик");
    expect(field(row, "Тема")).toBe("Геологоразведка");
    expect(field(row, "До начала")).toBe("90 дней");
    expect(field(row, "Организатор")).toBe("не определён");
    expect(field(row, "Площадка")).toBe("не определена");
    expect(within(row).getByRole("link", { name: "expo.example" })).toHaveAttribute("href", "https://expo.example/");
  });

  it("фильтры по теме и по региону сужают список", async () => {
    serve();
    await open();
    fireEvent.change(await screen.findByLabelText("Тема"), { target: { value: "Геологоразведка" } });
    expect(months()).toEqual(["Март 2027"]);
    fireEvent.change(screen.getByLabelText("Тема"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Регион"), { target: { value: "Тюменская область" } });
    expect(months()).toEqual(["Сентябрь 2027"]);
    // Выбранная область сразу раскрывает свои месяцы.
    expect(card("Осенний форум 2027")).toBeInTheDocument();
  });

  it("мир открывается отдельной картой, в фильтре его страны и темы", async () => {
    serve();
    await open();
    fireEvent.click(await screen.findByRole("button", { name: /Открыть карту «Мир»/ }));
    expect(months()).toEqual(["Ноябрь 2027"]);
    expect(within(screen.getByLabelText("Страна")).getAllByRole("option").map((one) => one.textContent)).toEqual(["Все страны", "ОАЭ"]);
    expect(within(screen.getByLabelText("Тема")).getAllByRole("option").map((one) => one.textContent)).toEqual(["Все темы", "Вся отрасль"]);
  });

  it("темы нет на другой карте: отбор снимается, а не оставляет пустой экран", async () => {
    serve();
    await open();
    fireEvent.change(await screen.findByLabelText("Тема"), { target: { value: "Геологоразведка" } });
    fireEvent.click(screen.getByRole("button", { name: /Открыть карту «Мир»/ }));
    expect(screen.getByLabelText("Тема")).toHaveValue("");
    expect(months()).toEqual(["Ноябрь 2027"]);
  });

  it("у прошедшего открываются принятые сигналы, номер ведёт на карточку", async () => {
    const server = serve();
    await open();
    fireEvent.click(await screen.findByRole("tab", { name: /^Прошли/ }));
    fireEvent.click(screen.getByRole("button", { name: /Открыть карту «Мир»/ }));
    fireEvent.click(month(/^Ноябрь 2026/));
    expect(server.calls.filter((call) => call.path.endsWith("/signals"))).toHaveLength(0);
    fireEvent.click(within(card("ADIPEC 2026")).getByRole("button", { name: "3 сигнала" }));
    const number = await screen.findByRole("link", { name: "Открыть карточку №20540" });
    expect(number).toHaveAttribute("href", "?screen=business-feed&q=%2320540");
    expect(screen.getByText("Отраслевой вестник")).toBeInTheDocument();
    expect(screen.getByText("источник не указан")).toBeInTheDocument();
    expect(screen.queryByText("Рынок обсудил цены")).not.toBeInTheDocument();
    fireEvent.click(tab(/^Слабые/));
    expect(screen.getByText("Рынок обсудил цены")).toBeInTheDocument();
    expect(screen.getByText(/Ещё 47 публикаций называют мероприятие, в ленты они не вошли/)).toBeInTheDocument();
  });

  it("записи одной серии связаны: из прошедшей видно следующую и наоборот", async () => {
    serve();
    await open();
    fireEvent.click(await screen.findByRole("button", { name: /Открыть карту «Мир»/ }));
    fireEvent.click(month(/^Ноябрь 2027/));
    const next = card("ADIPEC 2027");
    expect(field(next, "В 2026 году")).toBe("3 сигнала");
    fireEvent.click(within(next).getByRole("button", { name: "3 сигнала" }));
    const past = card("ADIPEC 2026");
    expect(tab(/^Прошли/)).toHaveAttribute("aria-selected", "true");
    expect(field(past, "Следующее")).toBe("1-4 ноября 2027");
  });

  it("запись ведёт на форму организатора, а без неё на его сайт", async () => {
    serve();
    await open();
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть все" }));
    fireEvent.click(within(card("Буровая неделя 2027")).getByRole("button", { name: "Записаться" }));
    const form = screen.getByRole("dialog", { name: "Записаться на Буровая неделя 2027" });
    expect(within(form).getByRole("link", { name: "Открыть форму регистрации" })).toHaveAttribute("href", "https://expo.example/ticket");
    expect(within(form).getByRole("link", { name: /^В календарь/ })).toHaveAttribute("href", "/api/industry-events/files/3.ics");
    fireEvent.click(within(form).getByRole("button", { name: "Закрыть подокно" }));
    fireEvent.click(within(card("Южный форум 2027")).getByRole("button", { name: "Записаться" }));
    expect(screen.getByRole("link", { name: "Открыть сайт организатора" })).toHaveAttribute("href", "https://expo.example/");
  });

  it("письмо себе открывается в той почте, которую выбрал человек", async () => {
    serve();
    await open();
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть все" }));
    fireEvent.click(within(card("Буровая неделя 2027")).getByRole("button", { name: "Записаться" }));
    const form = screen.getByRole("dialog", { name: "Записаться на Буровая неделя 2027" });
    const letter = within(form).getByRole("button", { name: /^Письмо себе/ });
    expect(within(form).queryByRole("link", { name: "Gmail" })).not.toBeInTheDocument();
    fireEvent.click(letter);
    expect(letter).toHaveAttribute("aria-expanded", "true");
    expect(within(form).getByText(/Письмо на anna@example\.test/)).toBeInTheDocument();
    // Почта в браузере открывается новой вкладкой, программа на компьютере без неё: иначе остаётся пустая вкладка.
    for (const name of ["Gmail", "Яндекс Почта", "Mail.ru"]) {
      expect(within(form).getByRole("link", { name })).toHaveAttribute("target", "_blank");
      expect(within(form).getByRole("link", { name })).toHaveAttribute("rel", "noopener noreferrer");
    }
    expect(within(form).getByRole("link", { name: "Почтовая программа" })).not.toHaveAttribute("target");
    fireEvent.click(letter);
    expect(within(form).queryByRole("link", { name: "Gmail" })).not.toBeInTheDocument();
  });

  it("«Я собираюсь» кладёт мероприятие в «Мои» и сохраняется на сервере", async () => {
    const server = serve();
    const { toast } = await open();
    await loaded();
    fireEvent.click(month(/^Апрель 2027/));
    fireEvent.click(within(card("Буровая неделя 2027")).getByRole("button", { name: "Записаться" }));
    expect(server.sent("PUT")).toHaveLength(0);
    fireEvent.click(screen.getByRole("checkbox", { name: /Я собираюсь/ }));
    // Галочка встаёт сразу, не дожидаясь сервера.
    expect(screen.getByRole("checkbox", { name: /Я собираюсь/ })).toBeChecked();
    expect(tab(/^Мои 0/)).toBeInTheDocument();
    await waitFor(() => expect(tab(/^Мои 1/)).toBeInTheDocument());
    expect(server.sent("PUT").map((call) => call.path)).toEqual(["/api/industry-events/3/plan"]);
    expect(toast).toHaveBeenCalledWith("Добавлено в «Мои»");
    fireEvent.click(tab(/^Мои 1/));
    expect(card("Буровая неделя 2027")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Выгрузить в календарь" })).toHaveAttribute("href", "/api/industry-events/files/my.ics");
    expect(screen.getByRole("link", { name: "Выгрузить в таблицу" })).toHaveAttribute("href", "/api/industry-events/files/my.xlsx");
  });

  it("отметка не сохранилась: человек это видит, в «Мои» ничего не попало", async () => {
    serve({}, (call) => (call.path.endsWith("/plan") ? json({ detail: "Мероприятие уже прошло" }, 409) : null));
    const { toast } = await open();
    await loaded();
    fireEvent.click(month(/^Апрель 2027/));
    fireEvent.click(within(card("Буровая неделя 2027")).getByRole("button", { name: "Записаться" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Я собираюсь/ }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Мероприятие уже прошло", "error"));
    await waitFor(() => expect(screen.getByRole("checkbox", { name: /Я собираюсь/ })).not.toBeChecked());
    expect(tab(/^Мои 0/)).toBeInTheDocument();
  });

  it("«Мои» показывают Россию и мир одним списком, какая бы карта ни была открыта", async () => {
    serve({ events: EVENTS.map((e) => ({ ...e, planned: e.id === 3 || e.id === 5 })) });
    await open();
    fireEvent.click(await screen.findByRole("tab", { name: "Мои 2" }));
    expect(months()).toEqual(["Апрель 2027", "Ноябрь 2027"]);
    fireEvent.click(screen.getByRole("button", { name: /Открыть карту «Мир»/ }));
    expect(months()).toEqual(["Апрель 2027", "Ноябрь 2027"]);
  });

  it("прошедшее из «Моих» можно убрать", async () => {
    const server = serve({ events: EVENTS.map((e) => ({ ...e, planned: e.id === 2 })) });
    await open();
    fireEvent.click(await screen.findByRole("tab", { name: "Мои 1" }));
    fireEvent.click(within(card("Энергетическая неделя 2026")).getByRole("button", { name: "Убрать из «Моих»" }));
    await waitFor(() => expect(tab(/^Мои 0/)).toBeInTheDocument());
    expect(server.sent("DELETE").map((call) => call.path)).toEqual(["/api/industry-events/2/plan"]);
  });

  it("пустые «Мои» предлагают ближайшие, сначала российские", async () => {
    serve();
    await open();
    fireEvent.click(await screen.findByRole("tab", { name: "Мои 0" }));
    const near = screen.getByRole("region", { name: "Ближайшие в России" });
    expect(within(near).getAllByRole("heading", { level: 3 }).map((one) => one.textContent)).toEqual(["Южный форум 2027", "Буровая неделя 2027"]);
    expect(screen.queryByRole("link", { name: "Выгрузить в календарь" })).not.toBeInTheDocument();
  });

  it("участник не видит правки, администратор видит", async () => {
    serve();
    await open();
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть все" }));
    expect(screen.queryByRole("button", { name: "Добавить" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Изменить/ })).not.toBeInTheDocument();
  });

  it("администратор добавляет мероприятие, отказ сервера остаётся в форме", async () => {
    let refused = true;
    const server = serve({ can_edit: true, countries: ["Россия", "ОАЭ"] }, (call) => {
      if (call.method !== "POST" || !refused) return null;
      refused = false;
      return json({ detail: "Мероприятие «Зимний форум 2028» уже есть в списке" }, 409);
    });
    const { toast } = await open();
    fireEvent.click(await screen.findByRole("button", { name: "Добавить" }));
    const form = screen.getByRole("dialog", { name: "Новое мероприятие" });
    const type = (label: string | RegExp, value: string) => fireEvent.change(within(form).getByLabelText(label), { target: { value } });
    type("Название", "Зимний форум 2028");
    type("Первый день", "2028-02-01");
    type("Последний день", "2028-02-03");
    type("Город", "Сочи");
    type("Официальный сайт", "https://winter.example/");
    type(/Как пишут в публикациях/, "Зимний форум, Winter Forum");
    fireEvent.click(within(form).getByRole("button", { name: "Добавить" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("уже есть в списке");
    fireEvent.click(within(form).getByRole("button", { name: "Добавить" }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Мероприятие добавлено"));
    expect(server.sent("POST")[1].body).toMatchObject({ name: "Зимний форум 2028", starts_on: "2028-02-01", ends_on: "2028-02-03", month: null,
      city: "Сочи", country: "Россия", site: "https://winter.example/", register: null, checked_on: "2026-12-30",
      variants: ["Зимний форум", "Winter Forum"] });
    expect(screen.queryByRole("dialog", { name: "Новое мероприятие" })).not.toBeInTheDocument();
    expect(tab(/^Впереди 6/)).toBeInTheDocument();
  });

  it("правка без точных дат: месяц вместо дней", async () => {
    const server = serve({ can_edit: true, countries: ["Россия"], events: EVENTS.map((e) => ({ ...e, variants: [e.short] })) });
    await open();
    await loaded();
    fireEvent.click(month(/^Апрель 2027/));
    fireEvent.click(screen.getByRole("button", { name: "Изменить Буровая неделя 2027" }));
    const form = screen.getByRole("dialog", { name: "Изменить мероприятие" });
    fireEvent.click(within(form).getByRole("radio", { name: "Известен только месяц" }));
    fireEvent.change(within(form).getByLabelText("Месяц"), { target: { value: "2027-05" } });
    fireEvent.click(within(form).getByRole("button", { name: "Сохранить" }));
    await waitFor(() => expect(server.sent("PUT")).toHaveLength(1));
    expect(server.sent("PUT")[0]).toMatchObject({ path: "/api/industry-events/3", body: { starts_on: null, ends_on: null, month: "2027-05",
      variants: ["Буровая неделя"] } });
    await waitFor(() => expect(months()).toContain("Май 2027"));
  });

  it("удаление спрашивает подтверждение", async () => {
    const server = serve({ can_edit: true, countries: ["Россия"] });
    const ask = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    await open();
    await loaded();
    fireEvent.click(month(/^Апрель 2027/));
    fireEvent.click(screen.getByRole("button", { name: "Изменить Буровая неделя 2027" }));
    fireEvent.click(screen.getByRole("button", { name: "Удалить мероприятие" }));
    await waitFor(() => expect(ask).toHaveBeenCalledTimes(1));
    expect(server.sent("DELETE")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Удалить мероприятие" }));
    await waitFor(() => expect(server.sent("DELETE").map((call) => call.path)).toEqual(["/api/industry-events/3"]));
    await waitFor(() => expect(tab(/^Впереди 4/)).toBeInTheDocument());
    ask.mockRestore();
  });

  it("публикации ещё ищутся: вместо «сигналов нет» так и написано", async () => {
    serve({ events: [event(1, { name: "Форум 2026", starts_on: "2026-11-10", ends_on: "2026-11-12", past: true, linking: true })] });
    await open();
    fireEvent.click(await screen.findByRole("tab", { name: "Прошли 1" }));
    fireEvent.click(month(/^Ноябрь 2026/));
    expect(within(card("Форум 2026")).getByRole("button", { name: "Ищем публикации" })).toBeDisabled();
  });

  it("публикации нашлись: экран узнаёт об этом сам, без обновления страницы", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = serve({ events: [event(1, { name: "Ноябрьский форум 2026", starts_on: "2026-11-10", ends_on: "2026-11-12", past: true, linking: true })] });
    await open();
    fireEvent.click(await screen.findByRole("tab", { name: "Прошли 1" }));
    fireEvent.click(month(/^Ноябрь 2026/));
    Object.assign(server.state.events[0], { linking: false, signals: 3 });
    await vi.advanceTimersByTimeAsync(3100);
    expect(await within(card("Ноябрьский форум 2026")).findByRole("button", { name: "3 сигнала" })).toBeInTheDocument();
    // Искать больше нечего: список сам себя не перечитывает.
    const asked = server.sent("GET").length;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(server.sent("GET")).toHaveLength(asked);
    vi.useRealTimers();
  });

  it("сбой загрузки: «Повторить» перечитывает, закончился вход: на экран входа", async () => {
    let broken = true;
    serve({}, () => (broken ? json({ detail: "Внутренняя ошибка" }, 500) : null));
    await open();
    expect(await screen.findByRole("alert")).toHaveTextContent("Не удалось загрузить конференции");
    broken = false;
    fireEvent.click(screen.getByRole("button", { name: "Повторить" }));
    expect(await screen.findByRole("tab", { name: "Впереди 5" })).toBeInTheDocument();
  });

  it("без входа экран не остаётся пустым", async () => {
    serve({}, () => json({ detail: "Not authenticated" }, 401));
    const { signedOut } = await open();
    await waitFor(() => expect(signedOut).toHaveBeenCalled());
  });
});
