import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  createDownload, createLinkCode, getIssues, getMyMaterials, getProfile, submitMaterial, unlinkTelegram, updateProfile,
} from "../api/cabinet";
import type { CabinetMaterial, Profile } from "../api/cabinet";
import { installTelegram, uninstallTelegram } from "../telegram/fakeTelegram";
import { IssuesTab } from "./IssuesTab";
import { MaterialsTab } from "./MaterialsTab";
import { MineTab } from "./MineTab";

// Экраны кабинета: материалы с путём и формой, выпуски со скачиванием, «Профиль» с настройками; у каждого экрана состояния
// «пусто», «загрузка» и «нет связи» с действием.

vi.mock("../api/cabinet", () => ({
  getMyMaterials: vi.fn(), submitMaterial: vi.fn(), getIssues: vi.fn(), createDownload: vi.fn(),
  getProfile: vi.fn(), updateProfile: vi.fn(), unlinkTelegram: vi.fn(), createLinkCode: vi.fn(),
}));

const VERDICTS = [{ value: "approved", label: "Полезный сигнал" }, { value: "reject", label: "Низкая ценность / шум" }];
const MATERIAL: CabinetMaterial = {
  id: 5, kind: "link", kind_label: "Ссылка + описание", title: "Контракт на ГРП", description: "Описание", url: null,
  companies: [], verdict: "approved", verdict_label: "Полезный сигнал", verdict_comment: null, has_file: false,
  file_name: null, author: "Анна", signal_id: 15, created_at: "2026-12-01T10:00:00Z", origin: "cabinet",
  path: [
    { step: "sent", state: "done", label: "Прислан" },
    { step: "otbor", state: "done", label: "«Отбор» взял: бизнес-лента" },
    { step: "signal", state: "done", label: "Сигнал №15", signal_id: 15 },
    { step: "issue", state: "waiting", label: "В выпуск пока не отмечен" },
  ],
};
const PROFILE: Profile = {
  id: 7, email: "member@example.test", role: "user", display_name: null, society_id: null, society: null, theme: "system",
  timezone: "Europe/Moscow", telegram_linked: true, telegram_username: "anna", telegram_linked_at: null,
};
const CHANNEL = "https://t.me/+AbCdEf123";
const noop = () => undefined;

describe("«Материалы»", () => {
  beforeEach(() => {
    vi.mocked(getMyMaterials).mockReset();
    vi.mocked(submitMaterial).mockReset();
  });

  it("свой материал с путём, номер сигнала открывает карточку", async () => {
    vi.mocked(getMyMaterials).mockResolvedValue({ ok: true, materials: [MATERIAL], total: 1, verdicts: VERDICTS });
    const open = vi.fn();
    render(<MaterialsTab isAdmin={false} onUnauthorized={noop} showToast={noop} onOpenCard={open} />);
    const path = await screen.findByRole("list", { name: "Путь материала" });
    expect(within(path).getAllByRole("listitem").map((item) => item.textContent)).toEqual(
      ["✓Прислан", "✓«Отбор» взял: бизнес-лента", "✓Сигнал №15", "…В выпуск пока не отмечен"]);
    fireEvent.click(within(path).getByRole("button", { name: "Сигнал №15" }));
    expect(open).toHaveBeenCalledWith(15);
    expect(screen.queryByRole("button", { name: "Все" })).toBeNull();
  });

  it("администратор переключается на все материалы", async () => {
    vi.mocked(getMyMaterials).mockResolvedValue({ ok: true, materials: [MATERIAL], total: 1, verdicts: VERDICTS });
    render(<MaterialsTab isAdmin onUnauthorized={noop} showToast={noop} />);
    fireEvent.click(await screen.findByRole("button", { name: "Все" }));
    await waitFor(() => expect(vi.mocked(getMyMaterials)).toHaveBeenLastCalledWith("all"));
  });

  it("форма отправляет материал той же шкалой с ключом формы и возвращает к списку", async () => {
    vi.mocked(getMyMaterials).mockResolvedValue({ ok: true, materials: [], total: 0, verdicts: VERDICTS });
    vi.mocked(submitMaterial).mockResolvedValue({ ok: true, created: true, material: { id: 9, title: "x" } });
    const toast = vi.fn();
    render(<MaterialsTab isAdmin={false} onUnauthorized={noop} showToast={toast} />);
    expect(await screen.findByText(/Материалов пока нет/)).toBeInTheDocument();
    // Кнопка одна: в пустом списке второй такой же нет.
    fireEvent.click(screen.getByRole("button", { name: "Прислать материал" }));
    // Новый экран: фокус на заголовке формы.
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Прислать материал" }));
    fireEvent.change(screen.getByLabelText("Ссылка"), { target: { value: "https://news.example.org/a" } });
    fireEvent.change(screen.getByLabelText("Заголовок одной строкой"), { target: { value: "Подрядчик по ГРП" } });
    fireEvent.change(screen.getByLabelText(/Описание/), { target: { value: "Итог тендера объявлен на совещании." } });
    fireEvent.change(screen.getByLabelText(/Компании/), { target: { value: "Татнефть, ТаграС" } });
    fireEvent.change(screen.getByLabelText("Ваша оценка"), { target: { value: "approved" } });
    fireEvent.click(screen.getByRole("button", { name: "Отправить материал" }));
    await waitFor(() => expect(submitMaterial).toHaveBeenCalled());
    const [material, key] = vi.mocked(submitMaterial).mock.calls[0];
    expect(material).toMatchObject({ kind: "link", url: "https://news.example.org/a", verdict: "approved",
      companies: ["Татнефть", "ТаграС"] });
    expect(key).toMatch(/^[A-Za-z0-9-]{8,64}$/);
    expect(toast).toHaveBeenCalledWith(expect.stringMatching(/^Материал отправлен/));
    const heading = await screen.findByRole("heading", { name: "Материалы" });
    // Форма закрылась: фокус на заголовке списка.
    await waitFor(() => expect(document.activeElement).toBe(heading));
  });

  it("нет связи: сообщение и «Повторить»; без шкалы оценок форма не открывается", async () => {
    vi.mocked(getMyMaterials).mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValue({ ok: true, materials: [MATERIAL], total: 1, verdicts: VERDICTS });
    render(<MaterialsTab isAdmin={false} onUnauthorized={noop} showToast={noop} />);
    const retry = await screen.findByRole("button", { name: "Повторить" });
    expect(screen.getByRole("button", { name: "Прислать материал" })).toBeDisabled();
    fireEvent.click(retry);
    expect(await screen.findByText("Контракт на ГРП")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Прислать материал" })).toBeEnabled();
  });

  it("ошибка сервера: состояние ошибки с «Повторить», а не «пусто»", async () => {
    const { ApiError } = await import("../api/client");
    vi.mocked(getMyMaterials).mockRejectedValueOnce(new ApiError(500, "Внутренняя ошибка"))
      .mockResolvedValue({ ok: true, materials: [MATERIAL], total: 1, verdicts: VERDICTS });
    render(<MaterialsTab isAdmin={false} onUnauthorized={noop} showToast={noop} />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.queryByText(/Материалов пока нет/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Повторить" }));
    expect(await screen.findByText("Контракт на ГРП")).toBeInTheDocument();
  });

  it("старый клиент Telegram без кнопки «Назад»: форма рисует свою «Отмену», отправка главной кнопкой", async () => {
    installTelegram({ version: "6.0" });
    vi.mocked(getMyMaterials).mockResolvedValue({ ok: true, materials: [], total: 0, verdicts: VERDICTS });
    render(<MaterialsTab isAdmin={false} onUnauthorized={noop} showToast={noop} />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Прислать материал" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Прислать материал" }));
    expect(await screen.findByRole("button", { name: "Отмена" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Отправить материал" })).toBeNull();
    uninstallTelegram();
  });
});

describe("«Выпуски»", () => {
  beforeEach(() => {
    vi.mocked(getIssues).mockReset();
    vi.mocked(createDownload).mockReset();
  });
  afterEach(uninstallTelegram);

  it("в браузере выпуск скачивается переходом по одноразовой ссылке", async () => {
    vi.mocked(getIssues).mockResolvedValue({ ok: true, issues: [{ month: "2026-10", label: "Октябрь 2026", materials: 21 }] });
    vi.mocked(createDownload).mockResolvedValue({ ok: true, url: "/api/downloads/tok", file_name: "a.pdf", expires_in: 300 });
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign, origin: window.location.origin });
    render(<IssuesTab onUnauthorized={noop} showToast={noop} />);
    expect(await screen.findByText("21 материал")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Скачать PDF выпуска: Октябрь 2026" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith(`${window.location.origin}/api/downloads/tok`));
    expect(createDownload).toHaveBeenCalledWith("issue_pdf", "2026-10");
    vi.unstubAllGlobals();
  });

  it("в Telegram отказ в окне скачивания не успех, ошибка библиотеки Telegram своим текстом", async () => {
    const telegram = installTelegram();
    vi.mocked(getIssues).mockResolvedValue({ ok: true, issues: [{ month: "2026-10", label: "Октябрь 2026", materials: 21 }] });
    vi.mocked(createDownload).mockResolvedValue({ ok: true, url: "/api/downloads/tok", file_name: "a.pdf", expires_in: 300 });
    const download = vi.mocked(telegram.app.downloadFile!);
    download.mockImplementationOnce((_params, callback) => callback?.(false));
    const showToast = vi.fn();
    render(<IssuesTab onUnauthorized={noop} showToast={showToast} />);
    const button = await screen.findByRole("button", { name: "Скачать PDF выпуска: Октябрь 2026" });
    fireEvent.click(button);
    await waitFor(() => expect(download).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(button).not.toBeDisabled());
    expect(telegram.app.HapticFeedback?.notificationOccurred).not.toHaveBeenCalledWith("success");
    download.mockImplementationOnce(() => {
      throw new Error("WebAppDownloadFilePopupOpened");
    });
    fireEvent.click(button);
    await waitFor(() => expect(showToast).toHaveBeenCalledWith("Окно скачивания уже открыто: закончите скачивание в нём.", "error"));
  });

  it("ошибка сервера: состояние ошибки с «Повторить»; у пустого списка «Обновить» перечитывает", async () => {
    const { ApiError } = await import("../api/client");
    vi.mocked(getIssues).mockRejectedValueOnce(new ApiError(500, "Внутренняя ошибка"))
      .mockResolvedValueOnce({ ok: true, issues: [] })
      .mockResolvedValueOnce({ ok: true, issues: [{ month: "2026-10", label: "Октябрь 2026", materials: 21 }] });
    render(<IssuesTab onUnauthorized={noop} showToast={noop} />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Повторить" }));
    expect(await screen.findByText(/Выпусков закрытых месяцев пока нет/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Обновить" }));
    expect(await screen.findByText("21 материал")).toBeInTheDocument();
  });

  it("пусто: выпусков закрытых месяцев нет", async () => {
    vi.mocked(getIssues).mockResolvedValue({ ok: true, issues: [] });
    render(<IssuesTab onUnauthorized={noop} showToast={noop} />);
    expect(await screen.findByText(/Выпусков закрытых месяцев пока нет/)).toBeInTheDocument();
  });

  it("загрузка: заготовки строк, затем «Связь медленная» с «Повторить»", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(getIssues).mockReturnValue(new Promise(() => undefined));
    render(<IssuesTab onUnauthorized={noop} showToast={noop} />);
    expect(screen.getByText("Загружаем выпуски").closest("[role=status]")).not.toBeNull();
    vi.advanceTimersByTime(10_001);
    expect(await screen.findByText("Связь медленная, данные ещё идут.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Повторить" })).toBeInTheDocument();
    vi.useRealTimers();
  });
});

describe("«Профиль»", () => {
  beforeEach(() => {
    vi.mocked(getProfile).mockReset();
    vi.mocked(updateProfile).mockReset();
    vi.mocked(unlinkTelegram).mockReset();
    vi.mocked(getProfile).mockResolvedValue({ ok: true, profile: PROFILE, societies: [{ id: 3, name: "Общество Юг" }] });
  });
  afterEach(uninstallTelegram);

  it("имя, общество и тема сохраняются; тема ставится сразу", async () => {
    vi.mocked(updateProfile).mockImplementation(async (patch) => ({ ok: true, profile: { ...PROFILE, ...patch } as Profile }));
    const onProfile = vi.fn();
    render(<MineTab onUnauthorized={noop} onLogout={noop} onProfile={onProfile} showToast={noop} />);
    fireEvent.change(await screen.findByLabelText(/^Имя/), { target: { value: "Анна" } });
    fireEvent.click(screen.getByRole("button", { name: "Сохранить имя" }));
    await waitFor(() => expect(updateProfile).toHaveBeenCalledWith({ display_name: "Анна" }));
    fireEvent.change(screen.getByLabelText("Общество"), { target: { value: "3" } });
    await waitFor(() => expect(updateProfile).toHaveBeenCalledWith({ society_id: 3 }));
    fireEvent.click(screen.getByLabelText("Тёмная"));
    expect(document.documentElement.dataset.theme).toBe("dark");
    await waitFor(() => expect(updateProfile).toHaveBeenCalledWith({ theme: "dark" }));
    expect(onProfile).toHaveBeenCalled();
  });

  it("несвязанная учётка на сайте получает одноразовый код и ссылку в Telegram с предупреждением", async () => {
    vi.mocked(getProfile).mockResolvedValue({ ok: true, profile: { ...PROFILE, telegram_linked: false, telegram_username: null },
      societies: [] });
    vi.mocked(createLinkCode).mockResolvedValue({ ok: true, code: "ABCD-EFGH", start_param: "link_ABCDEFGH",
      link: "https://t.me/oiltech_test_bot?startapp=link_ABCDEFGH", expires_in: 600 });
    render(<MineTab onUnauthorized={noop} onLogout={noop} onProfile={noop} showToast={noop} />);
    fireEvent.click(await screen.findByRole("button", { name: "Связать Telegram" }));
    expect(await screen.findByText("ABCD-EFGH")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Открыть в Telegram" })).toHaveAttribute(
      "href", "https://t.me/oiltech_test_bot?startapp=link_ABCDEFGH");
    expect(screen.getByText(/Никому его не пересылайте/)).toBeInTheDocument();
    expect(screen.getByText((_, element) => element?.tagName === "P"
      && /Код действует ещё 10:00/.test(element.textContent ?? ""))).toBeInTheDocument();
  });

  it("код связки после давнего входа на сайт: сначала пароль ещё раз, потом код", async () => {
    const { ApiError } = await import("../api/client");
    vi.mocked(getProfile).mockResolvedValue({ ok: true, profile: { ...PROFILE, telegram_linked: false, telegram_username: null },
      societies: [] });
    vi.mocked(createLinkCode)
      .mockRejectedValueOnce(new ApiError(428, "Введите пароль ещё раз: вход на сайт был давно."))
      .mockResolvedValueOnce({ ok: true, code: "ABCD-EFGH", start_param: "link_ABCDEFGH", link: null, expires_in: 600 });
    render(<MineTab onUnauthorized={noop} onLogout={noop} onProfile={noop} showToast={noop} />);
    fireEvent.click(await screen.findByRole("button", { name: "Связать Telegram" }));
    expect(await screen.findByText("Введите пароль ещё раз: вход на сайт был давно.")).toBeInTheDocument();
    const field = screen.getByLabelText("Пароль");
    expect(field).toHaveFocus();
    fireEvent.change(field, { target: { value: "Kx7#pLm2qRt9" } });
    fireEvent.click(screen.getByRole("button", { name: "Получить код" }));
    expect(await screen.findByText("ABCD-EFGH")).toBeInTheDocument();
    expect(vi.mocked(createLinkCode)).toHaveBeenLastCalledWith("Kx7#pLm2qRt9");
    expect(screen.queryByLabelText("Пароль")).toBeNull();
  });

  it("ошибка сервера при загрузке: состояние ошибки с «Повторить», а не вечная загрузка", async () => {
    const { ApiError } = await import("../api/client");
    vi.mocked(getProfile).mockRejectedValueOnce(new ApiError(500, "Внутренняя ошибка"))
      .mockResolvedValueOnce({ ok: true, profile: PROFILE, societies: [] });
    render(<MineTab onUnauthorized={noop} onLogout={noop} onProfile={noop} showToast={noop} />);
    const retry = await screen.findByRole("button", { name: "Повторить" });
    expect(screen.getByRole("alert")).toBeInTheDocument();
    fireEvent.click(retry);
    expect(await screen.findByRole("heading", { name: "Профиль" })).toBeInTheDocument();
  });

  it("связанная учётка в Telegram: часовой пояс устройства с тихими часами, заявка в канал сигналов внутри Telegram", async () => {
    const telegram = installTelegram({ initDataUnsafe: { user: { id: 4242, allows_write_to_pm: true } } });
    vi.mocked(getProfile).mockResolvedValue({ ok: true, profile: { ...PROFILE, timezone: "Asia/Novosibirsk" }, societies: [] });
    render(<MineTab onUnauthorized={noop} onLogout={noop} onProfile={noop} showToast={noop} botUsername="oiltech_test_bot"
      channelUrl={CHANNEL} />);
    const zone = await screen.findByText(/Asia\/Novosibirsk/);
    expect(zone.textContent).toMatch(/с 22:00 до 08:00/);
    expect(screen.getByText(/Бот может писать вам в личный чат/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Подать заявку в канал" }));
    expect(telegram.app.openTelegramLink).toHaveBeenCalledWith(CHANNEL);
  });

  it("в Telegram без разрешения писать: «Разрешить боту писать» спрашивает Telegram, после согласия кнопки нет", async () => {
    const requestWriteAccess = vi.fn((callback?: (allowed: boolean) => void) => callback?.(true));
    installTelegram({ initDataUnsafe: { user: { id: 4242, allows_write_to_pm: false } }, requestWriteAccess });
    const toast = vi.fn();
    render(<MineTab onUnauthorized={noop} onLogout={noop} onProfile={noop} showToast={toast} botUsername="oiltech_test_bot"
      channelUrl={null} />);
    fireEvent.click(await screen.findByRole("button", { name: "Разрешить боту писать" }));
    expect(requestWriteAccess).toHaveBeenCalled();
    expect(await screen.findByText(/Бот может писать вам в личный чат/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Разрешить боту писать" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Подать заявку в канал" })).toBeNull();
  });

  it("в браузере: ссылки на бота и в канал; у несвязанной учётки заявки в канал нет", async () => {
    const { unmount } = render(<MineTab onUnauthorized={noop} onLogout={noop} onProfile={noop} showToast={noop}
      botUsername="oiltech_test_bot" channelUrl={CHANNEL} />);
    expect(await screen.findByRole("link", { name: "Открыть бота" })).toHaveAttribute("href", "https://t.me/oiltech_test_bot");
    expect(screen.getByRole("link", { name: "Подать заявку в канал" })).toHaveAttribute("href", CHANNEL);
    unmount();
    vi.mocked(getProfile).mockResolvedValue({ ok: true, profile: { ...PROFILE, telegram_linked: false, telegram_username: null },
      societies: [] });
    render(<MineTab onUnauthorized={noop} onLogout={noop} onProfile={noop} showToast={noop} botUsername="oiltech_test_bot"
      channelUrl={CHANNEL} />);
    await screen.findByRole("button", { name: "Связать Telegram" });
    expect(screen.queryByRole("link", { name: "Подать заявку в канал" })).toBeNull();
  });

  it("отвязка Telegram спрашивает подтверждение родным окном Telegram", async () => {
    const telegram = installTelegram();
    vi.mocked(unlinkTelegram).mockResolvedValue({ ok: true, unlinked: true });
    const onLogout = vi.fn();
    render(<MineTab onUnauthorized={noop} onLogout={onLogout} onProfile={noop} showToast={noop} />);
    fireEvent.click(await screen.findByRole("button", { name: "Отвязать Telegram" }));
    await waitFor(() => expect(unlinkTelegram).toHaveBeenCalled());
    expect(telegram.app.showConfirm).toHaveBeenCalled();
    expect(onLogout).toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Выйти" })).toBeNull();
  });
});
