import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { getDocument, listDocuments, uploadDocument } from "../../api/documents";
import type { UploadedDocument } from "../../api/types";
import { clean, marks, open, prepare, reading, row, toast, unauthorized } from "./materialsTestScreen";
import { DETAILS, DOCUMENT } from "./materialsTestSupport";

// Документ с разбором в разделе «Материалы»: на месте материала, со страницами и сверкой чисел.

vi.mock("../../api/cabinet", () => ({ getMaterials: vi.fn(), submitMaterial: vi.fn(), createDownload: vi.fn() }));
vi.mock("../../api/materials", () => ({
  updateColleagueMaterial: vi.fn(), deleteColleagueMaterial: vi.fn(), colleagueMaterialFileUrl: (id: number) => `/api/materials/${id}/file`,
}));
vi.mock("../../api/documents", () => ({
  listDocuments: vi.fn(), getDocument: vi.fn(), deleteDocument: vi.fn(), uploadDocument: vi.fn(), documentOriginalUrl: (id: number) => `/api/documents/${id}/original`,
}));

beforeEach(prepare);
afterEach(clean);

describe("документ", () => {
  const facts = () => [...reading().querySelectorAll(".mlFacts li")].map((one) => one.textContent);
  const show = async (document: Partial<UploadedDocument> = {}, card = {}) => {
    vi.mocked(getDocument).mockResolvedValue({ ...DETAILS, document: { ...DOCUMENT, ...document }, card: { ...DETAILS.card!, ...card } });
    await open({ materials: [], documents: [{ ...DOCUMENT, ...document }] });
    await screen.findByText("Испытаны три скважины");
  };

  it("разбор открывается на месте материала: сведения, суть, пункты и факты со страницами", async () => {
    await show();
    expect(marks()).toEqual([["Что", "Документ", "PDF, 4 КБ"], ["Откуда", "Загрузка", "видите только вы"], ["Когда", "21\u00a0августа", "готов"], ["Нашли", "2 факта"]]);
    expect(within(reading()).getByText("107 страниц")).toBeInTheDocument();
    expect(facts()).toEqual(["1200 мподтверждёнглубина скважиныстраница 14", "80 %не подтверждёнснижение расходастраница 15"]);
  });

  it("неподтверждённое число видно сразу и названо, фильтр его прячет", async () => {
    await show();
    expect(within(reading()).getByText("В тексте документа не нашлось 1 числа из 2. Сверьте с оригиналом, прежде чем переносить в отчёт.")).toBeInTheDocument();
    fireEvent.click(within(reading()).getByRole("checkbox", { name: "Только подтверждённые" }));
    expect(facts()).toHaveLength(1);
  });

  it("страницы без текста и дата из названия файла отмечены", async () => {
    await show({ empty_anchors: 67 }, { date_source: "имя файла" });
    expect(within(reading()).getByText("Без текста 67 страниц из 107, разбор неполный.")).toBeInTheDocument();
    expect(within(reading()).getByText("из названия файла")).toBeInTheDocument();
  });

  it("разбор не удался: сказано без разметки страницы сервиса; список это тоже показывает", async () => {
    await show({ status: "failed", error_message: "OpenAI API error 520: <!DOCTYPE html><html>…</html>" });
    expect(within(reading()).getByText("OpenAI API error 520")).toBeInTheDocument();
    expect(row(screen.getByRole("list", { name: "Материалы" }), "Отчёт о ГРП")).toHaveTextContent("Не разобран");
  });

  it("сведения не загрузились: «Повторить» перечитывает; вход истёк: на экран входа", async () => {
    vi.mocked(getDocument).mockReset();
    vi.mocked(getDocument).mockRejectedValueOnce(new TypeError("Load failed")).mockResolvedValueOnce(DETAILS).mockRejectedValue(new ApiError(401, "нет входа"));
    const list = await open();
    fireEvent.click(row(list, "Отчёт о ГРП"));
    fireEvent.click(await within(reading()).findByRole("button", { name: "Повторить" }));
    expect(await within(reading()).findByText("Испытаны три скважины")).toBeInTheDocument();
    fireEvent.click(row(list, "Обзор рынка"));
    fireEvent.click(row(list, "Отчёт о ГРП"));
    await waitFor(() => expect(unauthorized).toHaveBeenCalled());
  });

  it("пока документ разбирается, список обновляется сам, а готовый разбор перечитывается", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await open({ materials: [], documents: [{ ...DOCUMENT, status: "processing", fact_count: null }] });
    expect(within(reading()).getAllByText("Идёт разбор")).toHaveLength(1);
    await waitFor(() => expect(getDocument).toHaveBeenCalledTimes(1));
    vi.mocked(listDocuments).mockResolvedValue({ ok: true, documents: [DOCUMENT] });
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    await waitFor(() => expect(getDocument).toHaveBeenCalledTimes(2));
    const asked = vi.mocked(listDocuments).mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(20000); });
    expect(listDocuments).toHaveBeenCalledTimes(asked);
  });

  it("отчёт уходит на разбор только с файлом и подтверждением", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Разобрать отчёт на факты" }));
    const dialog = screen.getByRole("dialog", { name: "Разобрать отчёт на факты" });
    const send = () => fireEvent.click(within(dialog).getByRole("button", { name: "Разобрать" }));
    send();
    expect(within(dialog).getAllByRole("alert").map((one) => one.textContent)).toEqual(["Выберите файл", "Без подтверждения файл в разбор не уйдёт"]);
    const report = new File(["%PDF-1.4"], "otchet.pdf", { type: "application/pdf" });
    fireEvent.change(dialog.querySelector("input[type=file]")!, { target: { files: [report] } });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /Подтверждаю, что вправе загрузить/ }));
    vi.mocked(uploadDocument).mockRejectedValueOnce(new ApiError(415, JSON.stringify({ detail: "Это скан без текста" }))).mockResolvedValue({ ok: true, duplicate: true, document: DOCUMENT });
    send();
    expect(await within(dialog).findByText("Это скан без текста")).toBeInTheDocument();
    send();
    await waitFor(() => expect(uploadDocument).toHaveBeenCalledWith(report, true));
    expect(await within(reading()).findByRole("heading", { name: "Отчёт о ГРП" })).toBeInTheDocument();
    expect(toast).toHaveBeenCalledWith("Такой файл уже был загружен");
  });
});
