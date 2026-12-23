import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConfirmHost } from "../shared/confirm";
import { TagsPage } from "./TagsPage";

const tagsFixture = [
  {
    id: 1,
    parent_name: null,
    name: "Бурение",
    name_en: "Drilling",
    description: "Бурение и заканчивание",
    keywords_json: ["бурение", "долото"],
    keywords_en_json: ["drilling"],
    negative_keywords_json: ["футбол"],
    enabled: true,
    sort_order: 10,
  },
  {
    id: 2,
    parent_name: "Бурение",
    name: "Наклонно-направленное",
    name_en: "",
    description: "",
    keywords_json: ["ННБ"],
    keywords_en_json: [],
    enabled: true,
    sort_order: 20,
  },
];

function json(payload: unknown) {
  return new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } });
}

const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
  const url = String(input);
  const method = init?.method ?? "GET";
  if (url === "/api/tags" && method === "GET") return Promise.resolve(json(tagsFixture));
  return Promise.resolve(json({ ok: true, saved: 2 }));
});

function groupOf(name: RegExp) {
  return screen.getByRole("button", { name }).parentElement as HTMLElement;
}

// Экран с окном подтверждения платформы, как в приложении.
function renderPage() {
  render(<><TagsPage onUnauthorized={() => {}} showToast={() => {}} /><ConfirmHost /></>);
}

function requests(method: string) {
  return fetchMock.mock.calls.filter(([, init]) => (init?.method ?? "GET") === method).map(([input]) => String(input));
}

function savedTags() {
  const put = fetchMock.mock.calls.find(([input, init]) => String(input) === "/api/tags" && init?.method === "PUT")!;
  return JSON.parse(String((put[1] as RequestInit).body)) as Array<Record<string, unknown>>;
}

describe("экран «Теги»", () => {
  beforeEach(() => {
    fetchMock.mockClear();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("направления свёрнуты, ключевые слова — чипсами с крестиком", async () => {
    const user = userEvent.setup();
    render(<TagsPage onUnauthorized={() => {}} showToast={() => {}} />);

    const toggle = await screen.findByRole("button", { name: /Бурение/ });
    // По умолчанию свёрнуто: полей направления не видно, в шапке: сводка.
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Направление")).not.toBeInTheDocument();
    expect(toggle).toHaveTextContent("1 подтег · 3 ключевых слова");

    await user.click(toggle);
    expect(screen.getByText("Направление")).toBeInTheDocument();
    expect(screen.queryByText("Родительский тег")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Добавить подтег" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Удалить «долото»" }));
    await user.type(screen.getByLabelText(/Ключевые слова RU: по ним ищем/), "турбобур{Enter}");
    await user.click(screen.getByRole("button", { name: "Сохранить" }));

    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([input, init]) => String(input) === "/api/tags" && init?.method === "PUT")).toBe(true);
    });
    const put = fetchMock.mock.calls.find(([input, init]) => String(input) === "/api/tags" && init?.method === "PUT")!;
    const saved = JSON.parse(String((put[1] as RequestInit).body)) as Array<Record<string, unknown>>;
    expect(saved.find((tag) => tag.name === "Бурение")?.keywords_json).toEqual(["бурение", "турбобур"]);
    expect(saved.find((tag) => tag.name === "Наклонно-направленное")?.keywords_json).toEqual(["ННБ"]);
  });

  it("удаление тега выше не раскрывает чужое новое направление, клиентский ключ не уходит на сервер", async () => {
    // Ревью F: ключ новой группы был позицией в списке и сдвигался при удалении.
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("button", { name: /Бурение/ });

    await user.click(screen.getByRole("button", { name: "+ Добавить направление" }));
    const firstName = screen.getByDisplayValue("Новое направление");
    await user.clear(firstName);
    await user.type(firstName, "Икс");
    await user.click(screen.getByRole("button", { name: /^Икс/ }));
    await user.click(screen.getByRole("button", { name: "+ Добавить направление" }));
    const secondName = screen.getByDisplayValue("Новое направление");
    await user.clear(secondName);
    await user.type(secondName, "Игрек");

    await user.click(screen.getByRole("button", { name: /^Бурение/ }));
    await user.click(within(groupOf(/^Бурение/)).getByRole("button", { name: "Удалить направление" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Удалить" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: /^Бурение/ })).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: /^Икс/ })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("button", { name: /^Игрек/ })).toHaveAttribute("aria-expanded", "true");

    await user.click(screen.getByRole("button", { name: "Сохранить" }));
    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([input, init]) => String(input) === "/api/tags" && init?.method === "PUT")).toBe(true);
    });
    const saved = savedTags();
    expect(saved.every((tag) => !("client_key" in tag))).toBe(true);
    // Подтег ушёл вместе с удалённым направлением: сервер его уже выключил, и «Сохранить» его не возвращает.
    expect(saved.map((tag) => tag.name)).toEqual(["Икс", "Игрек"]);
  });

  it("удаление сохранённого направления сначала спрашивает: «Отмена» ничего не трогает", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: /Бурение/ }));
    await user.click(screen.getByRole("button", { name: "Удалить направление" }));

    const dialog = screen.getByRole("dialog", { name: "Удалить направление?" });
    expect(dialog).toHaveTextContent("«Бурение» и 1 подтег удалятся сразу, без «Сохранить».");
    expect(dialog).toHaveTextContent("Карточки этой темы во всех месяцах перейдут в «Без темы»");
    expect(dialog).toHaveTextContent("вернутся, если снова добавить направление с тем же именем, подтеги добавляются отдельно.");
    await user.click(within(dialog).getByRole("button", { name: "Отмена" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(requests("DELETE")).toEqual([]);
    expect(screen.getByRole("button", { name: /^▸Бурение|^Бурение/ })).toBeInTheDocument();
  });

  it("подтег удаляется после подтверждения, направление остаётся", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: /Бурение/ }));
    await user.click(screen.getByRole("button", { name: "Удалить подтег" }));
    const dialog = screen.getByRole("dialog", { name: "Удалить подтег?" });
    expect(dialog).toHaveTextContent("«Наклонно-направленное» удалится сразу, без «Сохранить».");
    await user.click(within(dialog).getByRole("button", { name: "Удалить" }));

    await waitFor(() => expect(requests("DELETE")).toEqual(["/api/tags/2"]));
    await waitFor(() => expect(screen.queryByDisplayValue("Наклонно-направленное")).not.toBeInTheDocument());
    expect(screen.getByDisplayValue("Бурение")).toBeInTheDocument();
  });

  it("несохранённая тёзка направления уходит без вопроса и не забирает его подтеги", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: /Бурение/ }));
    await user.click(screen.getByRole("button", { name: "+ Добавить направление" }));
    const twinName = screen.getByDisplayValue("Новое направление");
    const twin = twinName.closest("[data-open]") as HTMLElement;
    await user.clear(twinName);
    await user.type(twinName, "Бурение");
    await user.click(within(twin).getByRole("button", { name: "Удалить направление" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(requests("DELETE")).toEqual([]);
    expect(screen.getAllByDisplayValue("Бурение")).toHaveLength(1);
    expect(screen.getByDisplayValue("Наклонно-направленное")).toBeInTheDocument();
  });
});
