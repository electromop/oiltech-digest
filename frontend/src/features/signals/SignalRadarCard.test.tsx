import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  createSignalFeedback,
  getSignalSummary,
  updateSignal,
} from "../../api/signals";
import type { Signal } from "../../api/types";
import { SignalRadarPage } from "./SignalRadarPage";
import {
  serve, tileValue, openMore, attribute, lastListQuery, renderRadar, drilling, ecology, resetRadarApi,
} from "./radarTestSupport";

// Экран технологического радара: плитки-фильтры, панель фильтров, форма оценки и строка карточки.

vi.mock("../../api/signals", () => ({
  listSignals: vi.fn(),
  getSignalSummary: vi.fn(),
  updateSignal: vi.fn(),
  editIssueMaterial: vi.fn(),
  createSignalFeedback: vi.fn(),
  returnSignal: vi.fn(),
  getSignalSearchHealth: vi.fn(),
  // Справочники атрибутов карточки (#97), тоже: списков атрибутов нет, остальное как было.
  getSignalDictionaries: vi.fn(() => Promise.reject(new Error("нет справочников"))),
}));

describe("экран для коллег заказчика: плитки, фильтры, форма и строка", () => {
  beforeEach(() => {
    resetRadarApi();
    serve([drilling, ecology]);
  });

  it("над радаром — плитки, как у «Бизнес-сигналов»: числа с сервера, поиск их не меняет", async () => {
    serve([drilling, ecology], { total: 76, new_7d: 18, in_digest: 3, with_feedback: 12, merged: 5 });
    const { container } = render(
      <SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />,
    );
    await screen.findByText("Всего сигналов");

    const tiles = {
      "Всего сигналов": "76",
      "Новые за 7 дней": "18",
      "В дайджесте": "3",
      "С обратной связью": "12",
    };
    for (const [label, value] of Object.entries(tiles)) expect(tileValue(label)).toBe(value);
    // Плитки «Объединено дублей» нет (решение владельца 23.10): число дублей: в раскрытой карточке.
    expect(screen.queryByText("Объединено дублей")).not.toBeInTheDocument();
    // Строки-сводки «N сигналов · N в дайджесте · обратная связь: N» больше нет.
    expect(container.querySelector(".signalRadarHeaderStats")).toBeNull();

    fireEvent.change(screen.getByRole("textbox", { name: /^Поиск/ }), { target: { value: "буровая" } });
    await waitFor(() => expect(lastListQuery().q).toBe("буровая"));
    expect(await screen.findByText("1 из 76 сигналов")).toBeInTheDocument();
    expect(tileValue("Всего сигналов")).toBe("76");
  });

  it("плитки — они же фильтры: нажатая показывает свои карточки, повторное нажатие снимает (23.10)", async () => {
    serve([drilling, ecology], { total: 76, new_7d: 18, in_digest: 3, with_feedback: 12 });
    renderRadar(false);
    const all = await screen.findByRole("button", { name: /Всего сигналов/ });
    expect(all).toHaveAttribute("aria-pressed", "true");
    expect(lastListQuery().tile).toBeUndefined();

    const fresh = screen.getByRole("button", { name: /Новые за 7 дней/ });
    fireEvent.click(fresh);
    await waitFor(() => expect(lastListQuery().tile).toBe("new_7d"));
    expect(fresh).toHaveAttribute("aria-pressed", "true");
    expect(all).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(screen.getByRole("button", { name: /С обратной связью/ }));
    await waitFor(() => expect(lastListQuery().tile).toBe("with_feedback"));

    fireEvent.click(screen.getByRole("button", { name: /С обратной связью/ }));
    await waitFor(() => expect(lastListQuery().tile).toBeUndefined());
    expect(all).toHaveAttribute("aria-pressed", "true");
  });

  it("выбор в дайджест обновляет плитку «В дайджесте»", async () => {
    vi.mocked(updateSignal).mockResolvedValue({ ok: true });
    let inDigest = 0;
    serve([drilling]);
    const counts = vi.mocked(getSignalSummary).getMockImplementation()!;
    vi.mocked(getSignalSummary).mockImplementation(async (query) => ({ ...(await counts(query)), in_digest: inDigest }));
    renderRadar(false);
    await screen.findByText("В дайджесте");
    expect(tileValue("В дайджесте")).toBe("0");

    inDigest = 1;
    fireEvent.click(await screen.findByRole("button", { name: "В дайджест" }));

    await waitFor(() => expect(tileValue("В дайджесте")).toBe("1"));
    expect(updateSignal).toHaveBeenCalledWith(21, { selected_for_digest: true });
  });

  it("в шапке панели — «N из M сигналов» по всему радару", async () => {
    renderRadar(false);
    expect(await screen.findByText("2 из 2 сигналов")).toBeInTheDocument();

    fireEvent.change(await screen.findByRole("combobox", { name: /^Тема/ }), { target: { value: "Экология" } });

    expect(await screen.findByText("1 из 2 сигналов")).toBeInTheDocument();
  });

  it("на виду поиск, тема и сортировка; остальное — за «Фильтры · N», условия — чипами со снятием", async () => {
    serve([drilling, { ...ecology, maturity: "proven" }]);
    renderRadar(false);
    await screen.findByRole("button", { name: "Раскрыть группу Экология" });

    // Вариант A (решение владельца 23.10): строка из трёх полей и кнопки; полей балла и дат нет.
    expect(screen.getByRole("textbox", { name: /^Поиск/ })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /^Тема/ })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /^Сортировка/ })).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: /^Решение платформы/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Расширенные фильтры" })).not.toBeInTheDocument();

    fireEvent.change(screen.getByRole("combobox", { name: /^Сортировка/ }), { target: { value: "score_asc" } });
    fireEvent.click(screen.getByRole("button", { name: "Фильтры" }));
    fireEvent.change(screen.getByRole("combobox", { name: /^Решение платформы/ }), { target: { value: "proven" } });
    await waitFor(() => expect(lastListQuery()).toMatchObject({ maturity: "proven", sort: "score_asc" }));
    expect(screen.getByRole("button", { name: "Фильтры · 1" })).toHaveAttribute("aria-expanded", "true");

    // Условие: чипом; крестик снимает его.
    fireEvent.click(screen.getByRole("button", { name: "Снять: Решение платформы: Подтверждено" }));
    await waitFor(() => expect(lastListQuery().maturity).toBeUndefined());
    expect(screen.getByRole("button", { name: "Фильтры" })).toBeInTheDocument();

    // «Сбросить» снимает всё и возвращает порядок.
    fireEvent.change(screen.getByRole("combobox", { name: /^Решение платформы/ }), { target: { value: "proven" } });
    fireEvent.change(screen.getByRole("combobox", { name: /^Тема/ }), { target: { value: "Экология" } });
    await waitFor(() => expect(lastListQuery()).toMatchObject({ maturity: "proven", theme: "Экология" }));
    fireEvent.click(screen.getByRole("button", { name: "Сбросить" }));
    await waitFor(() => expect(lastListQuery().maturity).toBeUndefined());
    const query = lastListQuery();
    // Без фильтров группы свёрнуты и карточек не запрашивают: порядок виден в поле.
    expect([query.theme, query.q]).toEqual([undefined, undefined]);
    expect(screen.getByRole("combobox", { name: /^Сортировка/ })).toHaveValue("score_desc");
  });

  // Задача владельца 03.11: дата поступления та же, что «Поступил» на карточке; поля «от» и «до» в одной ячейке.
  it("дата поступления: «от» и «до» в одной ячейке панели, период уходит на сервер одним фильтром", async () => {
    serve([drilling, { ...ecology, first_seen_at: "2026-10-05T09:00:00Z" }]);
    renderRadar(false);
    fireEvent.click(await screen.findByRole("button", { name: "Фильтры" }));
    const arrival = screen.getByRole("group", { name: "Дата поступления" });
    const from = within(arrival).getByLabelText("от");
    const to = within(arrival).getByLabelText("до");
    expect([from, to].map((input) => input.getAttribute("type"))).toEqual(["date", "date"]);

    fireEvent.change(from, { target: { value: "2026-10-01" } });

    await waitFor(() => expect(lastListQuery()).toMatchObject({ since: "2026-10-01" }));
    expect(lastListQuery().until).toBeUndefined();
    expect(await screen.findByText("1 из 2 сигналов")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Снять: Дата поступления: от 01.10.2026" })).toBeInTheDocument();

    fireEvent.change(to, { target: { value: "2026-10-15" } });

    await waitFor(() => expect(lastListQuery()).toMatchObject({ since: "2026-10-01", until: "2026-10-15" }));
    // Период как один фильтр: одно число на кнопке и один чип; «от» позже «до» выбрать нельзя.
    expect(screen.getByRole("button", { name: "Фильтры · 1" })).toBeInTheDocument();
    expect([from.getAttribute("max"), to.getAttribute("min")]).toEqual(["2026-10-15", "2026-10-01"]);

    fireEvent.click(screen.getByRole("button", { name: "Снять: Дата поступления: от 01.10.2026 до 15.10.2026" }));

    await waitFor(() => expect(lastListQuery().since).toBeUndefined());
    expect(lastListQuery().until).toBeUndefined();
    expect([from, to].map((input) => (input as HTMLInputElement).value)).toEqual(["", ""]);

    fireEvent.change(to, { target: { value: "2026-09-30" } });
    await waitFor(() => expect(lastListQuery()).toMatchObject({ until: "2026-09-30" }));
    expect(screen.getByRole("button", { name: "Снять: Дата поступления: до 30.09.2026" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Сбросить" }));

    await waitFor(() => expect(lastListQuery().until).toBeUndefined());
    expect((to as HTMLInputElement).value).toBe("");
  });

  it("форма ОС — поля как в остальных формах, «Отмена» и «Сохранить» справа; «Отмена» ничего не отправляет", async () => {
    renderRadar(false);
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));
    fireEvent.click(screen.getByRole("button", { name: "Оценить" }));

    for (const label of [
      "Оценка сигнала",
      "ID дубля",
      "Обоснование оценки",
      "Рекомендуемый заголовок",
      "Рекомендуемая формулировка сути",
      "Рекомендации AI-агенту",
    ]) {
      expect(screen.getByText(label).closest(".field")).toBeInTheDocument();
    }
    const buttons = screen.getByRole("button", { name: "Сохранить" }).parentElement!;
    expect(buttons).toHaveClass("signalFeedbackButtons");
    expect([...buttons.querySelectorAll("button")].map((item) => item.textContent)).toEqual(["Отмена", "Сохранить"]);

    fireEvent.change(screen.getByLabelText("Рекомендации AI-агенту"), { target: { value: "искать по-китайски" } });
    fireEvent.click(screen.getByRole("button", { name: "Отмена" }));

    expect(screen.queryByRole("button", { name: "Сохранить" })).not.toBeInTheDocument();
    expect(createSignalFeedback).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Оценить" }));
    expect(screen.getByLabelText("Рекомендации AI-агенту")).toHaveValue("");
  });

  it("после «Сохранить» форма закрывается, а счётчик отзывов растёт", async () => {
    renderRadar(false);
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));
    fireEvent.click(screen.getByRole("button", { name: "Оценить" }));

    fireEvent.change(screen.getByLabelText("Оценка сигнала"), { target: { value: "strong_signal" } });
    fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: "Сохранить" })).not.toBeInTheDocument());
    expect(createSignalFeedback).toHaveBeenCalledWith(expect.objectContaining({ signal_id: 21, verdict: "strong_signal" }));
    expect(screen.getByRole("heading", { name: "Оценки людей 1" })).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Оценки людей" })).getAllByRole("listitem")).toHaveLength(1);
  });

  // Решение владельца 03.11: счётчик считает записи «Оценок людей»; правка заголовка без оценки, причины и
  // комментария блоком не становится, и счётчик за ней не растёт.
  it("правка заголовка без оценки не меняет счётчик и не добавляет пустую оценку", async () => {
    renderRadar(false);
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));
    fireEvent.click(screen.getByRole("button", { name: "Оценить" }));

    fireEvent.change(screen.getByLabelText("Рекомендуемый заголовок"), { target: { value: "Буровой робот" } });
    fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: "Сохранить" })).not.toBeInTheDocument());
    expect(createSignalFeedback).toHaveBeenCalledWith(expect.objectContaining({ corrected_title: "Буровой робот" }));
    expect(screen.queryByRole("heading", { name: /^Оценки людей/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Оценки людей" })).not.toBeInTheDocument();
  });

  it("карточка — свёрнутая строка, как у «Бизнес-сигналов», и раскрывается", async () => {
    const { container } = render(
      <SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));

    // Заголовок: ссылка на первую ссылку-доказательство, под ним: мета карточки.
    const title = await screen.findByRole("link", { name: "Роботизированная буровая установка" });
    expect(title).toHaveAttribute("href", "https://worldoil.com/a");
    expect(title).toHaveAttribute("target", "_blank");
    // Под заголовком кто, где и когда: темы нет (строка в группе своей темы), поступление есть; решение платформы
    // и число публикаций в «Подробнее».
    const line = container.querySelector(".signalCardLine") as HTMLElement;
    expect(line).not.toHaveTextContent("Бурение");
    expect(line).toHaveTextContent("Поступил: 25.09.2026");
    expect(line).not.toHaveTextContent(/Решение платформы|ссылк/);
    expect(screen.getByText("№21")).toBeInTheDocument();
    // Тело свёрнуто: суть и публикации только по раскрытию.
    expect(screen.queryByText("Спутник мониторинга метана перестал выходить на связь.")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Оценить" })).not.toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));

    expect(screen.getByText("Спутник мониторинга метана перестал выходить на связь.")).toBeInTheDocument();
    // Поля прежнего судьи не показываются.
    expect(screen.queryByText("Почему сейчас")).not.toBeInTheDocument();
    expect(screen.queryByText("Переносимость")).not.toBeInTheDocument();
    expect(screen.getByText("Robotic rig")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Оценить" })).toBeInTheDocument();
    // Флаги свёрнуты под «Подробнее».
    expect(container.querySelector(".signalAttributes")).toBeNull();
    openMore(container);
    expect(attribute(container, "Решение платформы")).toBe("Наблюдать (по баллу и числу публикаций, не оценка людей)");
    expect(attribute(container, "Публикаций")).toBe("2");
    expect(attribute(container, "Поступил")).toBe("25.09.2026");

    fireEvent.click(screen.getByRole("button", { name: "Свернуть сигнал" }));
    expect(screen.queryByText("Спутник мониторинга метана перестал выходить на связь.")).not.toBeInTheDocument();
    // Надзаголовка «Signal Discovery» больше нет: экран по-русски.
    expect(screen.queryByText("Signal Discovery")).not.toBeInTheDocument();
    expect(container.querySelector(".signalRadarCard")).toBeNull();
  });

  it.each([
    [85, "Высокая", "Сильный", "ok"],
    [70, "Выше средней", "Полезный", "ok"],
    [50, "Средняя", "Наблюдать", "warn"],
    [20, "Низкая", "Слабый", "bad"],
  ])("балл %s со старой подписью «%s» показан ступенью словаря «%s», цветной", async (score, label, step, tone) => {
    serve([{ ...drilling, score, score_label: label }]);
    renderRadar(false);

    const badge = await screen.findByTitle("Балл судьи радара");
    expect(badge).toHaveTextContent(String(score));
    expect(badge).toHaveTextContent(step);
    expect(badge).not.toHaveTextContent(label);
    expect(badge).toHaveClass("scoreBadge", tone);
  });

  it("ссылки-доказательства — «издатель · дата публикации», под ними заголовок", async () => {
    const link = (id: number, fields: Record<string, unknown>) =>
      ({ id, signal_id: 21, article_id: null, evidence_type: "article", extracted_fact: null, summary_ru: null,
         strength: 0, raw_payload_json: {}, created_at: null, updated_at: null, title_ru: null, ...fields }) as never;
    serve([{
      ...drilling,
      evidence: [
        // 24.09 08:00 UTC, 11:00 по Москве: дата та же, что и у издателя.
        link(1, { source_url: "https://worldoil.com/a", title: "Robotic rig", title_ru: "Роботизированная буровая",
                  publisher: "worldoil.com", published_at: "2026-09-24T08:00:00Z" }),
        link(2, { source_url: "https://example.com/b", title: "Rig report", publisher: null, published_at: null }),
      ],
    }]);
    renderRadar(false);
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));

    const first = screen.getByText("worldoil.com · 24.09.2026").closest("a")!;
    expect(first).toHaveAttribute("href", "https://worldoil.com/a");
    expect(first).toHaveTextContent("Роботизированная буровая");
    // Без издателя: по-русски, без даты: без пустого «·»; тип материала («article») не показываем.
    expect(screen.getByText("источник").closest("a")).toHaveTextContent("Rig report");
    expect(screen.queryByText("source")).not.toBeInTheDocument();
    expect(screen.queryByText("article")).not.toBeInTheDocument();
  });

  it("вместо строки издателей — число ссылок и дата поступления, в раскрытой карточке", async () => {
    const { container } = render(
      <SignalRadarPage onUnauthorized={() => undefined} showToast={() => undefined} />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть группу Бурение" }));
    expect(container.querySelector(".signalPublisherChip")).toBeNull();

    fireEvent.click(await screen.findByRole("button", { name: "Раскрыть сигнал" }));
    openMore(container);

    expect(attribute(container, "Поступил")).toBe("25.09.2026");
    expect(attribute(container, "Публикаций")).toBe("2");
  });
});
