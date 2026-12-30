import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { createDownload, getMaterials, submitMaterial } from "../../api/cabinet";
import { deleteDocument, getDocument, listDocuments, uploadDocument } from "../../api/documents";
import { deleteColleagueMaterial, updateColleagueMaterial } from "../../api/materials";
import { installTelegram } from "../../telegram/fakeTelegram";
import { clean, LINK, marks, names, open, prepare, reading, row, toast, unauthorized } from "./materialsTestScreen";
import { answer, FILE, material, onPhone, READY, WAITING } from "./materialsTestSupport";
import { MaterialsPage } from "./MaterialsPage";

// Раздел «Материалы»: список, материал целиком, разбор документа и три окна. Запросы подставные.

vi.mock("../../api/cabinet", () => ({ getMaterials: vi.fn(), submitMaterial: vi.fn(), createDownload: vi.fn() }));
vi.mock("../../api/materials", () => ({
  updateColleagueMaterial: vi.fn(), deleteColleagueMaterial: vi.fn(), colleagueMaterialFileUrl: (id: number) => `/api/materials/${id}/file`,
}));
vi.mock("../../api/documents", () => ({
  listDocuments: vi.fn(), getDocument: vi.fn(), deleteDocument: vi.fn(), uploadDocument: vi.fn(), documentOriginalUrl: (id: number) => `/api/documents/${id}/original`,
}));

beforeEach(prepare);
afterEach(clean);

describe("список и чтение", () => {
  it("новые сверху; у каждой записи сказано, что это, откуда и где она сейчас", async () => {
    const list = await open();
    expect(names(list)).toEqual(["Подрядчик по ГРП на 2027 год", "Обзор рынка", "Отчёт о ГРП"]);
    expect(row(list, "Подрядчик по ГРП на 2027 год")).toHaveTextContent(/Ссылка через платформу.*Анна, 20.декабря.*Ждёт выпуска/);
    expect(row(list, "Обзор рынка")).toHaveTextContent(/Файл через Telegram.*Борис, 10.декабря.*«Отбор» не взял/);
    expect(row(list, "Отчёт о ГРП")).toHaveTextContent(/Документ с разбором.*21.августа.*2 факта/);
  });

  it("на компьютере первый материал открыт сразу: разметка, текст и сведения", async () => {
    const list = await open();
    expect(row(list, "Подрядчик по ГРП на 2027 год")).toHaveAttribute("aria-current", "true");
    expect(marks()).toEqual([["Что", "Ссылка", "worldoil.com"], ["Откуда", "Платформа", "через форму"], ["Кто прислал", "Анна", "20\u00a0декабря"], ["Оценка автора", "Сильный сигнал"]]);
    expect(within(reading()).getByText("Итог тендера объявлен на совещании.")).toBeInTheDocument();
    expect(within(reading()).getAllByRole("heading", { level: 3 }).map((one) => one.textContent)).toEqual(
      ["Что с ним сейчас", "Почему «Отбор» взял", "Почему «Сильный сигнал»", "Компании"]);
    expect(within(reading()).getByText("Татнефть, ТаграС")).toBeInTheDocument();
  });

  it("нажатие в списке меняет материал справа; причину отказа говорит путь, а не отдельный раздел", async () => {
    const list = await open();
    fireEvent.click(row(list, "Обзор рынка"));
    expect(within(reading()).getByRole("heading", { name: "Обзор рынка" })).toBeInTheDocument();
    expect(marks()[0]).toEqual(["Что", "Файл", "PDF, 2,3 МБ"]);
    expect(within(reading()).getByText("Общая статистика без нефтесервиса.")).toBeInTheDocument();
    expect(within(reading()).queryByRole("heading", { name: "Почему «Отбор» взял" })).toBeNull();
  });

  it("фильтры показывают число записей; «Мои» это присланное мной, документы отдельно", async () => {
    const list = await open();
    const group = screen.getByRole("group", { name: "Какие материалы показать" });
    expect(within(group).getAllByRole("button").map((one) => one.textContent)).toEqual(["Все 3", "Мои 1", "Документы 1"]);
    fireEvent.click(within(group).getByRole("button", { name: "Мои 1" }));
    expect(names(list)).toEqual(["Подрядчик по ГРП на 2027 год"]);
    fireEvent.click(within(group).getByRole("button", { name: "Документы 1" }));
    expect(names(list)).toEqual(["Отчёт о ГРП"]);
  });

  it("сервер прислал не все: список говорит, сколько более ранних осталось", async () => {
    vi.mocked(getMaterials).mockResolvedValue(answer([LINK], 201));
    vi.mocked(listDocuments).mockResolvedValue({ ok: true, documents: [] });
    render(<MaterialsPage isAdmin onUnauthorized={unauthorized} showToast={toast} />);
    expect(await screen.findByText("Здесь последние материалы, более ранних ещё 200")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Мои 1" }));
    expect(screen.queryByText(/более ранних/)).toBeNull();
  });

  it("участник видит только своё: ни фильтра, ни имён, ни документов, ни правки с удалением", async () => {
    const list = await open({ isAdmin: false, materials: [LINK] });
    expect(getMaterials).toHaveBeenCalledWith(false);
    expect(listDocuments).not.toHaveBeenCalled();
    expect(screen.getByText(/Этот список видите вы и администраторы\./)).toBeInTheDocument();
    expect(marks()).toEqual([["Что", "Ссылка", "worldoil.com"], ["Откуда", "Платформа", "через форму"], ["Когда", "20\u00a0декабря"], ["Ваша оценка", "Сильный сигнал"]]);
    expect(list).not.toHaveTextContent("Анна");
    expect(screen.queryByRole("group", { name: "Какие материалы показать" })).toBeNull();
    for (const name of ["Править", "Удалить", "Разобрать отчёт на факты"]) expect(screen.queryByRole("button", { name })).toBeNull();
    expect(screen.getAllByRole("button", { name: "Прислать материал" })).toHaveLength(1);
  });

  it("пусто: сказано, что делать, а кнопка отправки на экране одна", async () => {
    vi.mocked(getMaterials).mockResolvedValue(answer([]));
    render(<MaterialsPage isAdmin={false} onUnauthorized={unauthorized} showToast={toast} />);
    expect(await screen.findByText("Вы пока ничего не присылали.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Прислать материал" })).toHaveLength(1);
  });

  it("администратор видит всё: сервер спрошен обо всех, в пустом разделе так и сказано", async () => {
    vi.mocked(getMaterials).mockResolvedValue(answer([]));
    vi.mocked(listDocuments).mockResolvedValue({ ok: true, documents: [] });
    render(<MaterialsPage isAdmin onUnauthorized={unauthorized} showToast={toast} />);
    expect(await screen.findByText("Материалов пока нет. Пришлите первый.")).toBeInTheDocument();
    expect(getMaterials).toHaveBeenCalledWith(true);
    fireEvent.click(screen.getByRole("button", { name: "Мои 0" }));
    expect(screen.getByText("Вы пока ничего не присылали.")).toBeInTheDocument();
  });

  it("нет связи: сообщение с «Повторить», а не «пусто»", async () => {
    vi.mocked(getMaterials).mockRejectedValueOnce(new TypeError("Failed to fetch")).mockResolvedValueOnce(answer([LINK]));
    render(<MaterialsPage isAdmin={false} onUnauthorized={unauthorized} showToast={toast} />);
    fireEvent.click(await screen.findByRole("button", { name: "Повторить" }));
    expect(await screen.findByRole("list", { name: "Материалы" })).toBeInTheDocument();
    expect(unauthorized).not.toHaveBeenCalled();
  });

  it("вход истёк: на экран входа", async () => {
    vi.mocked(getMaterials).mockRejectedValue(new ApiError(401, "нет входа"));
    render(<MaterialsPage isAdmin={false} onUnauthorized={unauthorized} showToast={toast} />);
    await waitFor(() => expect(unauthorized).toHaveBeenCalled());
  });

  it("адрес кириллицей показан, как его написали", async () => {
    await open({ materials: [material({ url: "https://www.минэнерго.рф/news?id=1" })] });
    expect(marks()[0]).toEqual(["Что", "Ссылка", "минэнерго.рф"]);
  });
});

describe("список обновляется сам", () => {
  const FIRST = material({ progress: WAITING });
  const NEWER = material({ id: 8, title: "Прислал коллега", created_at: "2026-12-29T10:00:00+03:00", mine: false, progress: WAITING });
  const poll = async () => { await act(async () => { await vi.advanceTimersByTimeAsync(15000); }); };

  it("пока материал ждёт платформу; открытый сам материал новый сверху не сменяет", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const list = await open({ materials: [FIRST], documents: [] });
    vi.mocked(getMaterials).mockResolvedValue(answer([FIRST, NEWER]));
    await poll();
    expect(names(list)).toEqual(["Прислал коллега", "Подрядчик по ГРП на 2027 год"]);
    expect(within(reading()).getByRole("heading", { level: 2 })).toHaveTextContent("Подрядчик по ГРП на 2027 год");
  });

  it("не вышло обновить: прежний список остаётся, сверху сказано, что он прежний", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const list = await open({ materials: [FIRST], documents: [] });
    vi.mocked(getMaterials).mockRejectedValue(new TypeError("Failed to fetch"));
    await poll();
    expect(screen.getByRole("alert")).toHaveTextContent("Не удалось обновить материалы, на экране прежние.");
    expect(names(list)).toEqual(["Подрядчик по ГРП на 2027 год"]);
  });

  it("поздний ответ прежнего запроса не прячет только что полученное", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const list = await open({ materials: [FIRST], documents: [] });
    let late: (value: ReturnType<typeof answer>) => void = () => undefined;
    vi.mocked(getMaterials).mockImplementationOnce(() => new Promise((resolve) => { late = resolve; })).mockResolvedValue(answer([FIRST, NEWER]));
    await poll();
    await poll();
    expect(names(list)).toHaveLength(2);
    await act(async () => late(answer([FIRST])));
    expect(names(list)).toHaveLength(2);
  });
});

describe("куда ведут кнопки материала", () => {
  const link = (name: string) => screen.getByRole("link", { name }).getAttribute("href");

  it.each([
    ["technology", "waiting", "Открыть карточку в ленте", "?screen=signal-radar&q=%2315"],
    ["business", "arrived", "Открыть карточку в ленте", "?screen=business-feed&q=%2315"],
    ["other", "skipped", "Найти в «Отклонённых»", "?screen=signal-radar&q=%2315&hidden=1"],
    ["business", "stopped", "Найти в «Отклонённых»", "?screen=business-feed&q=%2315&hidden=1"],
  ] as const)("карточка: %s, %s", async (category, state, name, href) => {
    await open({ materials: [material({ progress: { ...READY, category, state } })] });
    expect(link("Открыть ссылку")).toBe("https://www.worldoil.com/news/frac");
    expect(link(name)).toBe(href);
  });

  it("участнику «Отклонённые» закрыты: ссылки туда нет; пока «Отбор» читает, карточки тоже нет", async () => {
    const list = await open({ isAdmin: false, materials: [FILE, material({ progress: WAITING })] });
    expect(link("Открыть ссылку")).toBeTruthy();
    expect(screen.queryByRole("link", { name: /карточк|Отклонённых/ })).toBeNull();
    fireEvent.click(row(list, "Обзор рынка"));
    expect(link("Скачать файл")).toBeTruthy();
    expect(screen.queryByRole("link", { name: /карточк|Отклонённых/ })).toBeNull();
  });

  it("в кабинете карточка открывается во вкладке «Лента», а ссылки в «Отклонённые» нет", async () => {
    const onOpenCard = vi.fn();
    const list = await open({ onOpenCard });
    fireEvent.click(screen.getByRole("button", { name: "Открыть карточку в ленте" }));
    expect(onOpenCard).toHaveBeenCalledWith(15);
    fireEvent.click(row(list, "Обзор рынка"));
    expect(screen.queryByRole("link", { name: "Найти в «Отклонённых»" })).toBeNull();
  });

  it("в браузере файл скачивается обычной ссылкой", async () => {
    await open({ materials: [FILE], documents: [] });
    expect(link("Скачать файл")).toBe("/api/materials/2/file");
  });

  it("Telegram: одноразовая ссылка на файл материала и документа, ошибка сервера сообщением", async () => {
    const telegram = installTelegram();
    vi.mocked(createDownload).mockResolvedValueOnce({ ok: true, url: "/api/downloads/abc", file_name: "обзор.pdf", expires_in: 300 })
      .mockRejectedValueOnce(new ApiError(429, JSON.stringify({ detail: "Слишком много скачиваний за час, повторите позже" })));
    const list = await open({ materials: [FILE] });
    fireEvent.click(screen.getByRole("button", { name: "Скачать файл" }));
    await waitFor(() => expect(telegram.app.downloadFile).toHaveBeenCalled());
    expect(createDownload).toHaveBeenCalledWith("material_file", "2");
    expect(vi.mocked(telegram.app.downloadFile!).mock.calls[0][0]).toEqual({ url: `${window.location.origin}/api/downloads/abc`, file_name: "обзор.pdf" });
    fireEvent.click(row(list, "Отчёт о ГРП"));
    fireEvent.click(screen.getByRole("button", { name: "Скачать файл" }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Слишком много скачиваний за час, повторите позже", "error"));
    expect(createDownload).toHaveBeenLastCalledWith("document_file", "9");
  });
});

describe("прислать материал", () => {
  const dialog = () => screen.getByRole("dialog", { name: "Прислать материал" });
  const type = (label: string | RegExp, value: string) => fireEvent.change(within(dialog()).getByLabelText(label), { target: { value } });
  const submit = () => fireEvent.click(within(dialog()).getByRole("button", { name: "Прислать" }));
  const problems = () => within(dialog()).queryAllByRole("alert").map((one) => one.textContent);

  async function openForm() {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Прислать материал" }));
  }

  it("пустая форма называет каждое незаполненное поле, фокус на первом; ничего не уходит", async () => {
    await openForm();
    submit();
    expect(problems()).toEqual(["Вставьте адрес, он начинается с http:// или https://", "Назовите материал одной строкой", "Напишите чуть подробнее, хотя бы 20 знаков", "Выберите оценку"]);
    expect(document.activeElement).toBe(within(dialog()).getByLabelText(/Адрес страницы/));
    expect(submitMaterial).not.toHaveBeenCalled();
  });

  it("ссылка уходит со всеми полями и ключом формы, окно закрывается, новый материал открыт", async () => {
    await openForm();
    vi.mocked(submitMaterial).mockResolvedValue({ ok: true, created: true, material: { id: 5, title: "x" } });
    vi.mocked(getMaterials).mockResolvedValue(answer([LINK, FILE, material({ id: 5, title: "Электрический флот ГРП", created_at: "2026-12-01T10:00:00+03:00", progress: WAITING })]));
    type("Адрес страницы", " https://news.example.org/a ");
    type("Заголовок одной строкой", "Электрический флот ГРП");
    type("О чём материал и чем он важен", "Подрядчик перевёл флот на питание от сети.");
    type("Ваша оценка", "strong_signal");
    type(/Почему такая оценка/, "расход упал");
    type(/Компании/, "Татнефть, ТаграС;");
    submit();
    await waitFor(() => expect(submitMaterial).toHaveBeenCalled());
    const [sent, key, file] = vi.mocked(submitMaterial).mock.calls[0];
    expect(sent).toEqual({ kind: "link", url: "https://news.example.org/a", title: "Электрический флот ГРП", description: "Подрядчик перевёл флот на питание от сети.",
      verdict: "strong_signal", verdict_comment: "расход упал", companies: ["Татнефть", "ТаграС"] });
    expect(key).toMatch(/^[A-Za-z0-9-]{8,64}$/);
    expect(file).toBeNull();
    expect(await within(reading()).findByRole("heading", { name: "Электрический флот ГРП" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(toast).toHaveBeenCalledWith("Материал отправлен. «Отбор» прочитает его за несколько часов");
  });

  it("файл даёт заголовок, у события нет ни адреса, ни файла; отказ сервера остаётся в окне", async () => {
    await openForm();
    fireEvent.click(within(dialog()).getByRole("radio", { name: /Файл/ }));
    submit();
    expect(problems()[0]).toBe("Выберите файл");
    const picked = new File(["%PDF-1.4"], "Отчёт_бурение_2026.pdf", { type: "application/pdf" });
    fireEvent.change(dialog().querySelector("input[type=file]")!, { target: { files: [picked] } });
    expect(within(dialog()).getByLabelText(/Заголовок/)).toHaveValue("Отчёт бурение 2026");
    expect(within(dialog()).getByRole("button", { name: /Отчёт_бурение_2026\.pdf/ })).toBeInTheDocument();
    fireEvent.change(dialog().querySelector("input[type=file]")!, { target: { files: [new File(["%PDF-1.4"], "Нужный отчёт.pdf")] } });
    expect(within(dialog()).getByLabelText(/Заголовок/)).toHaveValue("Нужный отчёт");
    type(/Заголовок/, "Мой заголовок");
    fireEvent.change(dialog().querySelector("input[type=file]")!, { target: { files: [picked] } });
    expect(within(dialog()).getByLabelText(/Заголовок/)).toHaveValue("Мой заголовок");
    fireEvent.click(within(dialog()).getByRole("radio", { name: /Событие/ }));
    expect(within(dialog()).queryByLabelText(/Адрес страницы/)).toBeNull();
    type(/Что произошло/, "Подрядчик открыл учебный полигон.");
    type(/Ваша оценка/, "reject");
    vi.mocked(submitMaterial).mockRejectedValue(new ApiError(429, JSON.stringify({ detail: "Не больше 20 материалов в час" })));
    submit();
    expect(await within(dialog()).findByText("Не больше 20 материалов в час")).toBeInTheDocument();
    expect(vi.mocked(submitMaterial).mock.calls[0][0]).toMatchObject({ kind: "event", url: undefined });
    expect(vi.mocked(submitMaterial).mock.calls[0][2]).toBeNull();
    expect(within(dialog()).getByRole("button", { name: "Прислать" })).toBeEnabled();
  });

  // Escape, нажатие мимо окна и крестик закрывают его одинаково.
  const escape = () => fireEvent(dialog(), new Event("cancel", { cancelable: true }));
  const fill = () => {
    fireEvent.click(within(dialog()).getByRole("radio", { name: /Событие/ }));
    type(/Заголовок/, "Учебный полигон");
    type(/Что произошло/, "Подрядчик открыл учебный полигон.");
    type(/Ваша оценка/, "reject");
  };

  it("закрыли случайно: набранное на месте; «Отмена» его стирает", async () => {
    await openForm();
    fill();
    escape();
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Прислать материал" }));
    expect(within(dialog()).getByRole("radio", { name: /Событие/ })).toBeChecked();
    expect(within(dialog()).getByLabelText(/Заголовок/)).toHaveValue("Учебный полигон");
    fireEvent.click(within(dialog()).getByRole("button", { name: "Отмена" }));
    fireEvent.click(screen.getByRole("button", { name: "Прислать материал" }));
    expect(within(dialog()).getByLabelText(/Заголовок/)).toHaveValue("");
  });

  it("пока отправляется, окно не закрыть и второй раз не послать; потом форма пуста", async () => {
    await openForm();
    fill();
    let sent: (value: Awaited<ReturnType<typeof submitMaterial>>) => void = () => undefined;
    vi.mocked(submitMaterial).mockImplementation(() => new Promise((resolve) => { sent = resolve; }));
    submit();
    fireEvent.submit(dialog().querySelector("form")!);
    escape();
    expect(within(dialog()).getByRole("button", { name: "Отмена" })).toBeDisabled();
    expect(submitMaterial).toHaveBeenCalledTimes(1);
    await act(async () => sent({ ok: true, created: true, material: { id: 5, title: "x" } }));
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Прислать материал" }));
    expect(within(dialog()).getByLabelText(/Заголовок/)).toHaveValue("");
  });

  it("обрыв связи: подсказка и набранное остаются; вход истёк: на экран входа", async () => {
    await openForm();
    fill();
    vi.mocked(submitMaterial).mockRejectedValueOnce(new TypeError("Failed to fetch")).mockRejectedValueOnce(new ApiError(401, "нет входа"));
    submit();
    expect(await within(dialog()).findByText("Не удалось отправить материал. Проверьте связь и попробуйте ещё раз")).toBeInTheDocument();
    expect(within(dialog()).getByLabelText(/Заголовок/)).toHaveValue("Учебный полигон");
    submit();
    await waitFor(() => expect(unauthorized).toHaveBeenCalled());
  });
});

describe("администратор", () => {
  it("правит поля материала, вид и файл не меняются", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Править" }));
    const dialog = screen.getByRole("dialog", { name: "Править материал" });
    expect(within(dialog).queryByRole("radio")).toBeNull();
    expect(within(dialog).getByLabelText("Адрес страницы")).toHaveValue(LINK.url);
    fireEvent.change(within(dialog).getByLabelText("Заголовок одной строкой"), { target: { value: "Подрядчик выбран" } });
    fireEvent.change(within(dialog).getByLabelText(/Почему такая оценка/), { target: { value: "" } });
    vi.mocked(updateColleagueMaterial).mockResolvedValue({ ok: true, material: LINK });
    fireEvent.click(within(dialog).getByRole("button", { name: "Сохранить" }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Материал сохранён"));
    expect(updateColleagueMaterial).toHaveBeenCalledWith(1, { title: "Подрядчик выбран", description: LINK.description, url: LINK.url, verdict: "strong_signal",
      verdict_comment: "", companies: ["Татнефть", "ТаграС"] });
    expect(getMaterials).toHaveBeenCalledTimes(2);
  });

  it("удаляет только после подтверждения; отказ сервера сообщением, запись остаётся", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const list = await open();
    fireEvent.click(screen.getByRole("button", { name: "Удалить" }));
    await waitFor(() => expect(confirm).toHaveBeenCalledWith("Материал «Подрядчик по ГРП на 2027 год» удалится безвозвратно, а его карточка уйдёт из лент."));
    expect(deleteColleagueMaterial).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    vi.mocked(deleteColleagueMaterial).mockRejectedValue(new ApiError(409, JSON.stringify({ detail: "Сигнал уже в дайджесте" })));
    fireEvent.click(screen.getByRole("button", { name: "Удалить" }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Сигнал уже в дайджесте", "error"));
    fireEvent.click(row(list, "Отчёт о ГРП"));
    vi.mocked(deleteDocument).mockResolvedValue({ ok: true });
    fireEvent.click(screen.getByRole("button", { name: "Удалить" }));
    const asked = vi.mocked(getMaterials).mock.calls.length;
    await waitFor(() => expect(deleteDocument).toHaveBeenCalledWith(9));
    expect(toast).toHaveBeenLastCalledWith("Документ удалён");
    await waitFor(() => expect(vi.mocked(getMaterials).mock.calls.length).toBeGreaterThan(asked));
  });
});

describe("телефон и Telegram", () => {
  beforeEach(onPhone);

  it("сначала список; материал открывается своим экраном, возврат ведёт к той же строке", async () => {
    const list = await open();
    expect(screen.queryByRole("region", { name: "Выбранный материал" })).toBeNull();
    Object.defineProperty(window, "scrollY", { value: 640, configurable: true });
    fireEvent.click(row(list, "Обзор рынка"));
    expect(screen.queryByRole("list", { name: "Материалы" })).toBeNull();
    expect(window.scrollTo).toHaveBeenLastCalledWith({ top: 0 });
    const back = screen.getByRole("button", { name: "Все материалы" });
    expect(document.activeElement).toBe(back);
    fireEvent.click(back);
    expect(window.scrollTo).toHaveBeenLastCalledWith({ top: 640 });
    expect(document.activeElement).toBe(row(screen.getByRole("list", { name: "Материалы" }), "Обзор рынка"));
  });

  it("в Telegram об удалении спрашивает родное окно, длинный заголовок в нём короче", async () => {
    const telegram = installTelegram({ showConfirm: vi.fn((_text: string, callback: (ok: boolean) => void) => callback(false)) });
    const list = await open({ materials: [material({ title: "Б".repeat(200), has_file: true })] });
    fireEvent.click(row(list, "Б".repeat(200)));
    fireEvent.click(screen.getByRole("button", { name: "Удалить" }));
    await waitFor(() => expect(telegram.app.showConfirm).toHaveBeenCalled());
    const [text] = vi.mocked(telegram.app.showConfirm!).mock.calls[0];
    expect(text).toMatch(/^Материал «Б{79}…» удалится безвозвратно вместе с файлом, а его карточка уйдёт из лент\.$/);
    expect(text.length).toBeLessThanOrEqual(256);
    expect(deleteColleagueMaterial).not.toHaveBeenCalled();
  });

  it("присланный материал открывается своим экраном, «Мои материалы» ведёт к его строке", async () => {
    await open({ isAdmin: false });
    fireEvent.click(screen.getByRole("button", { name: "Прислать материал" }));
    fireEvent.click(screen.getByRole("radio", { name: /Событие/ }));
    fireEvent.change(screen.getByLabelText(/Заголовок/), { target: { value: "Новый раствор" } });
    fireEvent.change(screen.getByLabelText(/Что произошло/), { target: { value: "Испытали на трёх скважинах." } });
    fireEvent.change(screen.getByLabelText(/Ваша оценка/), { target: { value: "strong_signal" } });
    vi.mocked(submitMaterial).mockResolvedValue({ ok: true, created: true, material: { id: 7, title: "x" } });
    vi.mocked(getMaterials).mockResolvedValue(answer([material({ id: 7, title: "Новый раствор", progress: WAITING }), FILE]));
    fireEvent.click(screen.getByRole("button", { name: "Прислать" }));
    expect(await screen.findByRole("heading", { name: "Новый раствор" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Мои материалы" }));
    expect(document.activeElement).toBe(row(screen.getByRole("list", { name: "Материалы" }), "Новый раствор"));
  });

  it("«Назад» в Telegram закрывает окно, потом материал, потом прячется", async () => {
    const telegram = installTelegram();
    const list = await open();
    expect(telegram.back.visible).toBe(false);
    fireEvent.click(row(list, "Подрядчик по ГРП на 2027 год"));
    fireEvent.click(screen.getByRole("button", { name: "Править" }));
    act(() => telegram.back.click());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(reading()).toBeInTheDocument();
    act(() => telegram.back.click());
    expect(screen.getByRole("list", { name: "Материалы" })).toBeInTheDocument();
    expect(telegram.back.visible).toBe(false);
  });
});
