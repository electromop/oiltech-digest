import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConfirmHost } from "../shared/confirm";
import { UsersPage } from "./UsersPage";

describe("UsersPage", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("показывает допуск и отмечает учётки, которые завели сами на экране входа", async () => {
    const users = [
      { id: 1, email: "admin@example.com", role: "admin", created_at: "2026-10-01T09:00:00Z",
        admitted_at: "2026-10-19T08:52:00Z", self_registered: false },
      // 22:30 UTC 15.11 по Москве уже 16.11.
      { id: 25, email: "stranger@example.com", role: "user", created_at: "2026-11-15T22:30:00Z", admitted_at: null,
        self_registered: true },
      { id: 26, email: "colleague@example.com", role: "user", created_at: "2026-11-16T07:00:00Z", admitted_at: null,
        self_registered: false },
    ];
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(JSON.stringify({ users }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }))));

    render(<UsersPage onUnauthorized={() => undefined} showToast={() => undefined} currentUserId={1} onOwnRoleChange={() => undefined} />);

    expect(await screen.findByDisplayValue("есть с 19.10.2026")).toBeInTheDocument();
    expect(screen.getAllByDisplayValue("ждёт кода")).toHaveLength(2);
    expect(screen.getByText("Учётку завели сами на экране входа 16.11.2026.")).toBeInTheDocument();
    expect(screen.getAllByText(/Учётку завели сами/)).toHaveLength(1);
  });

  it("после смены чужого пароля перечитывает список: сервер снял допуск", async () => {
    let admitted: string | null = "2026-10-19T08:52:00Z";
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      if ((init?.method ?? "GET") === "PATCH") {
        admitted = null;
        return Promise.resolve(new Response(JSON.stringify({ ok: true, user: { id: 26 } }), { status: 200 }));
      }
      const users = [{ id: 26, email: "colleague@example.com", role: "user", created_at: "2026-10-01T09:00:00Z",
        admitted_at: admitted, self_registered: false }];
      return Promise.resolve(new Response(JSON.stringify({ users }), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("prompt", vi.fn(() => "brand-new-password"));
    const user = userEvent.setup();

    render(<UsersPage onUnauthorized={() => undefined} showToast={() => undefined} currentUserId={1} onOwnRoleChange={() => undefined} />);
    expect(await screen.findByDisplayValue("есть с 19.10.2026")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Сменить пароль" }));

    expect(await screen.findByDisplayValue("ждёт кода")).toBeInTheDocument();
  });

  it("окно смены своего пароля предупреждает: сессии на других устройствах закроются, Telegram отвяжется", async () => {
    const users = [{ id: 1, email: "chief@example.com", role: "admin", created_at: "2026-10-01T09:00:00Z",
      admitted_at: "2026-10-19T08:52:00Z", self_registered: false, telegram_linked: true }];
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(JSON.stringify({ users }), { status: 200 }))));
    const prompt = vi.fn((_message?: string) => null);
    vi.stubGlobal("prompt", prompt);
    const user = userEvent.setup();

    render(<UsersPage onUnauthorized={() => undefined} showToast={() => undefined} currentUserId={1} onOwnRoleChange={() => undefined} />);
    await user.click(await screen.findByRole("button", { name: "Сменить пароль" }));

    expect(prompt).toHaveBeenCalledTimes(1);
    expect(String(prompt.mock.calls[0][0])).toContain("Сессии на других устройствах закроются. Связанный Telegram отвяжется.");
  });

  it("роль меняется только после подтверждения с последствием; отмена оставляет прежнюю", async () => {
    const users = [
      { id: 1, email: "chief@example.com", role: "admin", created_at: "2026-10-01T09:00:00Z",
        admitted_at: "2026-10-19T08:52:00Z", self_registered: false },
      { id: 26, email: "colleague@example.com", role: "user", created_at: "2026-10-01T09:00:00Z",
        admitted_at: "2026-10-19T08:52:00Z", self_registered: false },
    ];
    const patched: string[] = [];
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === "PATCH") patched.push(`${String(input)} ${String(init.body)}`);
      return Promise.resolve(new Response(JSON.stringify({ ok: true, users }), { status: 200 }));
    }));
    const user = userEvent.setup();
    render(<><UsersPage onUnauthorized={() => undefined} showToast={() => undefined} currentUserId={1} onOwnRoleChange={() => undefined} /><ConfirmHost /></>);
    await screen.findByDisplayValue("colleague@example.com");
    // Первый выбор роли в форме «Добавить пользователя», дальше по учёткам списка.
    const [, own, colleague] = screen.getAllByRole("combobox", { name: "Роль" });

    await user.selectOptions(own, "user");
    const demote = screen.getByRole("dialog", { name: "Снять права администратора?" });
    expect(demote).toHaveTextContent("Это ваша учётка chief@example.com. Настройки закроются сразу");
    await user.click(within(demote).getByRole("button", { name: "Отмена" }));
    expect(own).toHaveValue("admin");
    expect(patched).toEqual([]);

    await user.selectOptions(colleague, "admin");
    const promote = screen.getByRole("dialog", { name: "Дать права администратора?" });
    expect(promote).toHaveTextContent("colleague@example.com сможет менять настройки платформы, роли и пароли других учёток.");
    await user.click(within(promote).getByRole("button", { name: "Дать права" }));
    await waitFor(() => expect(patched).toEqual(['/api/users/26 {"role":"admin"}']));
  });

  it("права для учётки, которую завели сами: вопрос говорит об этом и о коде допуска", async () => {
    const users = [
      { id: 1, email: "chief@example.com", role: "admin", created_at: "2026-10-01T09:00:00Z",
        admitted_at: "2026-10-19T08:52:00Z", self_registered: false },
      { id: 27, email: "co11eague@example.com", role: "user", created_at: "2026-11-15T22:30:00Z", admitted_at: null,
        self_registered: true },
    ];
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(JSON.stringify({ users }), { status: 200 }))));
    const user = userEvent.setup();
    render(<><UsersPage onUnauthorized={() => undefined} showToast={() => undefined} currentUserId={1}
      onOwnRoleChange={() => undefined} /><ConfirmHost /></>);
    await screen.findByDisplayValue("co11eague@example.com");

    await user.selectOptions(screen.getAllByRole("combobox", { name: "Роль" })[2], "admin");

    expect(screen.getByRole("dialog", { name: "Дать права администратора?" })).toHaveTextContent(
      "Учётку завели сами на экране входа 16.11.2026. Код допуска ещё не введён.");
  });

  it("удаление учётки называет, что уйдёт без возврата; отмена ничего не удаляет", async () => {
    const users = [{ id: 26, email: "colleague@example.com", role: "user", created_at: "2026-10-01T09:00:00Z",
      admitted_at: "2026-10-19T08:52:00Z", self_registered: false }];
    const methods: string[] = [];
    vi.stubGlobal("fetch", vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
      methods.push(init?.method ?? "GET");
      return Promise.resolve(new Response(JSON.stringify({ ok: true, users }), { status: 200 }));
    }));
    const user = userEvent.setup();
    render(<><UsersPage onUnauthorized={() => undefined} showToast={() => undefined} currentUserId={1}
      onOwnRoleChange={() => undefined} /><ConfirmHost /></>);
    await screen.findByDisplayValue("colleague@example.com");

    await user.click(screen.getByRole("button", { name: "Удалить" }));
    const dialog = screen.getByRole("dialog", { name: "Удалить пользователя?" });
    // Диктор читает последствие вместе с заголовком.
    expect(dialog).toHaveAccessibleDescription(expect.stringContaining("colleague@example.com удалится без возврата"));
    await user.click(within(dialog).getByRole("button", { name: "Отмена" }));
    expect(methods).toEqual(["GET"]);

    await user.click(screen.getByRole("button", { name: "Удалить" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Удалить" }));
    await waitFor(() => expect(methods).toEqual(["GET", "DELETE", "GET"]));
  });

  it("снял права с себя: список не перечитывается, приложение обновляет сессию", async () => {
    const users = [{ id: 1, email: "chief@example.com", role: "admin", created_at: "2026-10-01T09:00:00Z",
      admitted_at: "2026-10-19T08:52:00Z", self_registered: false }];
    const requests: string[] = [];
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      requests.push(`${init?.method ?? "GET"} ${String(input)}`);
      return Promise.resolve(new Response(JSON.stringify({ ok: true, users }), { status: 200 }));
    }));
    const showToast = vi.fn();
    const onOwnRoleChange = vi.fn();
    const user = userEvent.setup();
    render(<><UsersPage onUnauthorized={() => undefined} showToast={showToast} currentUserId={1}
      onOwnRoleChange={onOwnRoleChange} /><ConfirmHost /></>);
    await screen.findByDisplayValue("chief@example.com");

    await user.selectOptions(screen.getAllByRole("combobox", { name: "Роль" })[1], "user");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Снять права" }));

    await waitFor(() => expect(onOwnRoleChange).toHaveBeenCalledTimes(1));
    expect(requests).toEqual(["GET /api/users", "PATCH /api/users/1"]);
    expect(showToast).toHaveBeenCalledWith("Права администратора сняты");
  });
});
