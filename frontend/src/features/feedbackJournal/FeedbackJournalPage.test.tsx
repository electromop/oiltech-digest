import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AlarmDecision, ReactionDecision } from "../../api/feedbackJournal";
import { check, edit, feedbackServer, json, rule } from "./feedbackTestServer";
import { FeedbackJournalPage } from "./FeedbackJournalPage";

const toast = vi.fn();

function open(server: ReturnType<typeof feedbackServer>, search = "?screen=feedback-journal") {
  window.history.replaceState(null, "", `/${search}`);
  vi.stubGlobal("fetch", server.fetchMock);
  // jsdom окно не прокручивает.
  vi.stubGlobal("scrollBy", vi.fn());
  return render(<FeedbackJournalPage onUnauthorized={() => undefined} showToast={toast} />);
}

const lane = (name: string) => screen.findByRole("region", { name });
const unfold = async (name: string) => {
  const found = await lane(name);
  fireEvent.click(within(found).getByRole("button", { expanded: false }));
  return found;
};

beforeEach(() => toast.mockReset());
afterEach(() => vi.unstubAllGlobals());

describe("«Ждут решения»", () => {
  it("при входе показывает, сколько решений ждёт и до какого срока, а ленты свёрнуты", async () => {
    open(feedbackServer({ decisions: [rule(1, "Рядовые контракты"), rule(2, "Подборки новостей"), edit(7)] }));

    expect(await screen.findByRole("tab", { name: /Ждут решения\s*3/ })).toHaveAttribute("aria-selected", "true");
    const panel = screen.getByRole("region", { name: "Статистика раздела" });
    expect(panel).toHaveTextContent("3решения ждут вас");
    expect(panel).toHaveTextContent("Новые правила решите до понедельника, 4 января, 09:00");
    expect(within(await lane("«Отбор»")).getByText("Рядовые контракты", { selector: ".lnNext" })).toBeInTheDocument();
    expect(await lane("Правки участников")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Согласовать/ })).not.toBeInTheDocument();
  });

  it("лента, где всё решено, стоит последней, а решённая при человеке не уезжает из-под рук", async () => {
    const accepted = { id: "accept" as const, at: "2026-12-28T08:00:00+00:00", by: "admin@example.test", reason: null };
    const names = () => screen.getAllByRole("region").map((one) => one.getAttribute("aria-label")).filter((one) => one !== "Статистика раздела");
    const seen = open(feedbackServer({ decisions: [edit(6, { outcome: accepted, can_decide: false }), rule(1, "Рядовые контракты")] }));
    await lane("«Отбор»");
    expect(names()).toEqual(["«Отбор»", "Правки участников"]);
    seen.unmount();

    open(feedbackServer({ decisions: [rule(1, "Рядовые контракты"), edit(7)] }));
    const otbor = await unfold("«Отбор»");
    fireEvent.click(within(otbor).getByRole("button", { name: /^Согласовать правило/ }));
    expect(await screen.findByRole("tab", { name: /Ждут решения\s*1/ })).toBeInTheDocument();
    expect(names()).toEqual(["«Отбор»", "Правки участников"]);
  });

  it("раскрытая лента ведёт по решениям по одному, решение можно вернуть", async () => {
    const server = feedbackServer({ decisions: [rule(1, "Рядовые контракты"), rule(2, "Подборки новостей")] });
    open(server);
    const otbor = await unfold("«Отбор»");
    expect(within(otbor).getByRole("heading", { level: 3, name: "Рядовые контракты" })).toBeInTheDocument();

    fireEvent.click(within(otbor).getByRole("button", { name: /^Согласовать правило/ }));

    const next = await within(otbor).findByRole("heading", { level: 3, name: "Подборки новостей" });
    expect(server.posts).toEqual([{ path: "proposals/1/decision", body: { decision: "approve" } }]);
    await waitFor(() => expect(next).toHaveFocus());
    expect(screen.getByRole("tab", { name: /Ждут решения\s*1/ })).toBeInTheDocument();
    fireEvent.click(within(otbor).getByRole("button", { name: "Отменить последнее" }));
    expect(await within(otbor).findByRole("heading", { level: 3, name: "Рядовые контракты" })).toBeInTheDocument();
    expect(server.posts[1]).toEqual({ path: "proposals/1/undo", body: {} });
  });

  it("когда проверка не дала ответа, спрашивает причину и отправляет её с решением", async () => {
    const server = feedbackServer({ checks: [check(5, { verdict: "unseen", toward_total: 1, away_total: 1 })],
      decisions: [rule(1, "Рядовые контракты", { approval: { verdict: "unseen", allowed: true, needs_reason: true, labels_needed: 0 } })] });
    open(server);
    const otbor = await unfold("«Отбор»");
    expect(within(otbor).getAllByText("Нужна причина").length).toBeGreaterThan(0);

    fireEvent.click(within(otbor).getByRole("button", { name: /^Согласовать правило/ }));
    const reason = await within(otbor).findByRole("textbox", { name: /Почему согласовать/ });
    await waitFor(() => expect(reason).toHaveFocus());
    expect(reason).not.toHaveAttribute("aria-invalid", "true");
    // Поле осталось пустым: экран говорит, чего не хватает, и ничего не отправляет.
    fireEvent.click(within(otbor).getByRole("button", { name: /^Согласовать с причиной/ }));
    expect(reason).toHaveAccessibleDescription("Напишите причину, без неё согласовать нельзя.");
    expect(reason).toHaveAttribute("aria-invalid", "true");
    expect(server.posts).toEqual([]);
    fireEvent.change(reason, { target: { value: "Эксперт пять раз поправил это вручную" } });
    expect(reason).toHaveAccessibleDescription("");
    fireEvent.click(within(otbor).getByRole("button", { name: /^Согласовать с причиной/ }));

    await waitFor(() => expect(server.posts).toEqual([{ path: "proposals/1/decision",
      body: { decision: "approve", reason: "Эксперт пять раз поправил это вручную" } }]));
  });

  it("согласовать правило, которое сделало хуже, нельзя: остаётся отклонить", async () => {
    const server = feedbackServer({ checks: [check(5, { verdict: "worse", toward_total: 0, away_total: 5 })],
      decisions: [rule(1, "Рядовые контракты", { approval: { verdict: "worse", allowed: false, needs_reason: false, labels_needed: 0 } })] });
    open(server);
    const otbor = await unfold("«Отбор»");

    expect(within(otbor).getByText("Проверка против")).toBeInTheDocument();
    expect(within(otbor).queryByRole("button", { name: /^Согласовать/ })).not.toBeInTheDocument();
    expect(within(otbor).getByRole("button", { name: /^Отклонить/ })).toBeInTheDocument();
  });

  it("разметка сохраняется по одной карточке, продолжается с места и открывает «Согласовать»", async () => {
    const discrepancies = [101, 102, 103].map((id) => ({ key: `flow:${id}`, signal_id: id, label: `Contract ${id}`, before: "брать", after: "не брать" }));
    const server = feedbackServer({
      checks: [check(5, { verdict: "unseen", flow: { total: 100, changed: 12, pct: 12, sample_pct: 12, discrepancies } })],
      decisions: [rule(1, "Рядовые контракты", { approval: { verdict: "unseen", allowed: false, needs_reason: false, labels_needed: 3 } })],
    });
    const first = open(server);
    let otbor = await unfold("«Отбор»");
    expect(within(otbor).getByRole("heading", { name: "Чей ответ верный?" })).toBeInTheDocument();
    // Заголовок по-русски и суть приходят с карточкой: судить по английскому заголовку нельзя.
    expect(await within(otbor).findByRole("heading", { level: 4, name: "№101 Карточка 101" })).toBeInTheDocument();
    expect(within(otbor).getByText("Суть.")).toBeInTheDocument();
    // Кнопки стоят в том же порядке, что ответы над ними.
    expect(within(otbor).getAllByRole("button", { name: /^Верно|^Оба/ }).map((one) => one.textContent))
      .toEqual(["Верно прежнее1", "Верно новое2", "Оба неверны3"]);
    fireEvent.click(within(otbor).getByRole("button", { name: /^Верно новое/ }));
    await waitFor(() => expect(server.posts).toEqual([{ path: "checks/5/labels", body: { labels: [{ key: "flow:101", answer: "new" }] } }]));
    first.unmount();

    // Ушли и вернулись: первая карточка уже размечена.
    open(server);
    otbor = await unfold("«Отбор»");
    expect(within(otbor).getByRole("progressbar", { name: "Размечено карточек" })).toHaveAttribute("aria-valuenow", "1");
    expect(within(otbor).getByRole("heading", { level: 4, name: /102/ })).toBeInTheDocument();
    // Клавишами: 1 верно прежнее, 2 верно новое, 3 оба неверны.
    fireEvent.keyDown(within(otbor).getByRole("heading", { name: "Чей ответ верный?" }), { key: "1" });
    const last = await within(otbor).findByRole("heading", { level: 4, name: /103/ });
    await waitFor(() => expect(server.posts).toHaveLength(2));
    const resume = server.pause();
    fireEvent.keyDown(last, { key: "3" });
    // Пока сервер пересчитывает, экран говорит об этом и лишнее нажатие ответом не считает.
    expect(within(otbor).getByText("Все карточки размечены, пересчитываем проверку.")).toBeInTheDocument();
    fireEvent.keyDown(last, { key: "1" });
    resume();

    expect(await within(otbor).findByRole("button", { name: /^Согласовать правило/ })).toBeInTheDocument();
    expect(server.posts.slice(1).map((one) => one.body)).toEqual([
      { labels: [{ key: "flow:102", answer: "old" }] }, { labels: [{ key: "flow:103", answer: "neither" }] }]);
  });

  it("ответы разметки уходят сразу: при медленной связи следующие одной пачкой, а закрытая вкладка досылает остаток", async () => {
    const discrepancies = [101, 102, 103, 104, 105].map((id) => (
      { key: `flow:${id}`, signal_id: id, label: `Contract ${id}`, before: "брать", after: "не брать" }));
    const server = feedbackServer({
      checks: [check(5, { verdict: "unseen", flow: { total: 100, changed: 12, pct: 12, sample_pct: 12, discrepancies } })],
      decisions: [rule(1, "Рядовые контракты", { approval: { verdict: "unseen", allowed: false, needs_reason: false, labels_needed: 5 } })],
    });
    open(server);
    const question = within(await unfold("«Отбор»")).getByRole("heading", { name: "Чей ответ верный?" });
    const sent = () => server.posts.map((one) => (one.body as { labels: Array<{ key: string }> }).labels.map((label) => label.key));

    let resume = server.pause();
    for (const key of ["1", "2", "3"]) fireEvent.keyDown(question, { key });
    expect(sent()).toEqual([["flow:101"]]);
    resume();
    await waitFor(() => expect(sent()).toEqual([["flow:101"], ["flow:102", "flow:103"]]));

    resume = server.pause();
    fireEvent.keyDown(question, { key: "1" });
    await waitFor(() => expect(sent()).toHaveLength(3));
    fireEvent.keyDown(question, { key: "1" });
    fireEvent(window, new Event("pagehide"));
    expect(sent().slice(2)).toEqual([["flow:104"], ["flow:105"]]);
    resume();
  });

  const alarm: AlarmDecision = {
    key: "alarm:9", id: 9, kind: "alarm", at: "2026-12-24T06:00:00+00:00", outcome: null, can_decide: true, can_undo: false, agent: "otbor",
    agent_label: "«Отбор»", windows: { before: 400, after: 380, days: 14 },
    shifts: [{ key: "technology", label: "принято «технология»", before: 25, after: 5, before_count: 100, after_count: 19, unit: "%" }],
    rollback: { stops: [{ id: 3, name: "Подборки новостей", text: "Подборки новостей не брать.", event_ids: [11, 12], quotes: [] }], returns: [] },
  };

  it("о сдвиге решений говорит словами: правила оставляют или откатывают с подтверждением", async () => {
    const server = feedbackServer({ decisions: [alarm] });
    open(server);
    const lanes = await unfold("Агент решает иначе");
    expect(within(lanes).getByRole("heading", { level: 3, name: "«Отбор» реже берёт технологии" })).toBeInTheDocument();
    expect(within(lanes).getByText("Подборки новостей не брать.")).toBeInTheDocument();

    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false);
    fireEvent.click(within(lanes).getByRole("button", { name: /^Откатить к прежним/ }));
    await waitFor(() => expect(confirm).toHaveBeenCalledWith("1 правило перестанет действовать сразу. Вернуть можно в «Истории правил»."));
    expect(server.posts).toEqual([]);
    fireEvent.click(within(lanes).getByRole("button", { name: /^Оставить правила/ }));

    await waitFor(() => expect(server.posts).toEqual([{ path: "alarms/9/keep", body: {} }]));
    expect(await screen.findByRole("heading", { name: "Готово, принято 1 решение" })).toBeInTheDocument();
  });

  it("из «Откуда правило» открывается карточка и отметка эксперта с выделенными словами", async () => {
    open(feedbackServer({ decisions: [rule(1, "Рядовые контракты")] }));
    const otbor = await unfold("«Отбор»");
    const source = within(otbor).getByRole("button", { name: /№501.*Контракт на бурение 40 скважин/ });
    source.focus();

    fireEvent.click(source);

    const panel = await screen.findByRole("dialog", { name: "Карточка 501" });
    expect(within(panel).getByText("рядовой контракт", { selector: "mark" })).toBeInTheDocument();
    expect(within(panel).getByText("Убрана из лент")).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: /Открыть карточку в «Отклонённых»/ }))
      .toHaveAttribute("href", "?screen=business-feed&q=%23501&hidden=1");
    fireEvent.click(within(panel).getByRole("button", { name: "Закрыть" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(source).toHaveFocus();
  });

  it("плашки, поиск и витрина отбирают ленты, «Сбросить» возвращает всё", async () => {
    open(feedbackServer({ decisions: [rule(1, "Рядовые контракты"), edit(7)] }));
    await lane("«Отбор»");

    fireEvent.click(screen.getByRole("button", { name: /1\s*Правки участников/ }));
    expect(screen.queryByRole("region", { name: "«Отбор»" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Сбросить" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Найти решение" }), { target: { value: "502" } });
    expect(screen.getByRole("status")).toHaveTextContent("Показано 1 из 2");
    expect(screen.queryByRole("region", { name: "«Отбор»" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Сбросить" }));
    fireEvent.click(screen.getByRole("button", { name: "Бизнес-лента" }));
    expect(screen.queryByRole("region", { name: "Правки участников" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "«Отбор»" })).toBeInTheDocument();
  });

  it("ссылка с карточки открывает её правку, принятую можно взять назад", async () => {
    const server = feedbackServer({ decisions: [rule(1, "Рядовые контракты"), edit(6, { signal_title: "Другая карточка" }), edit(7)] });
    open(server, "?screen=feedback-journal&action=7");

    const edits = await lane("Правки участников");
    expect(within(edits).getByRole("heading", { level: 3, name: "Пилот роботизированной буровой" })).toBeInTheDocument();
    expect(within(edits).getByRole("row", { name: "Регион Россия Европа" })).toBeInTheDocument();
    fireEvent.click(within(edits).getByRole("button", { name: /^Принять правку/ }));
    fireEvent.click(await within(edits).findByRole("button", { name: "Отменить последнее" }));

    await waitFor(() => expect(server.posts.map((one) => one.path)).toEqual(["proposals/7/decision", "proposals/7/undo"]));
  });

  it("прочитанный отклик потребителя уходит в решённое, но в число решений не входит", async () => {
    const reaction: ReactionDecision = { key: "reaction:504", id: 504, kind: "reaction", at: "2026-12-24T06:00:00+00:00", outcome: null,
      can_decide: true, can_undo: false, signal_id: 504, signal_title: "Контракт на кислотную обработку", showcase: "business",
      reactions: [{ id: 31, reaction: "Мало фактов", day: "2026-12-24" }], result: "Мало фактов: 1" };
    const server = feedbackServer({ decisions: [reaction] });
    open(server);
    expect(await screen.findByRole("tab", { name: "Ждут решения" })).toBeInTheDocument();
    const lanes = await unfold("Отклики потребителя");

    fireEvent.click(within(lanes).getByRole("button", { name: /^Понятно/ }));

    await waitFor(() => expect(server.posts).toEqual([{ path: "reactions/504/seen", body: { reactions: [31] } }]));
  });

  it("когда решать нечего, говорит, когда придут новые правила", async () => {
    open(feedbackServer());

    expect(await screen.findByRole("heading", { name: "Решать нечего" })).toBeInTheDocument();
    expect(screen.getByText(/Новые правила появятся в понедельник, 4 января, в 09:00/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Открыть историю правил" }));
    expect(await screen.findByText(/Правил ещё не было/)).toBeInTheDocument();
  });

  it("отказ сервера показывает словами и перечитывает раздел", async () => {
    const server = feedbackServer({ decisions: [rule(1, "Рядовые контракты")] });
    open(server);
    const otbor = await unfold("«Отбор»");
    server.refuse(409, "предложение уже не ждёт решения: отклонено");

    fireEvent.click(within(otbor).getByRole("button", { name: /^Согласовать правило/ }));

    await waitFor(() => expect(toast).toHaveBeenCalledWith("предложение уже не ждёт решения: отклонено", "error"));
    expect(within(otbor).getByRole("heading", { level: 3, name: "Рядовые контракты" })).toBeInTheDocument();
    expect(server.fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/waiting"))).toHaveLength(2);
  });

  it("участнику кнопок решений не показывает, а закрытый ему раздел называет причину", async () => {
    const seen = open(feedbackServer({ decisions: [rule(1, "Рядовые контракты", { can_decide: false })] }));
    const otbor = await unfold("«Отбор»");
    expect(within(otbor).getByText("Решает администратор.")).toBeInTheDocument();
    expect(within(otbor).queryByRole("button", { name: /^(Согласовать|Отклонить)/ })).not.toBeInTheDocument();
    seen.unmount();

    const closed = feedbackServer();
    closed.fetchMock.mockImplementation(async () => json({ detail: "Вкладку открыли только администратору" }, 403));
    open(closed);
    expect(await screen.findByText("Вкладку открыли только администратору")).toBeInTheDocument();
  });
});
