import { render, screen, within } from "@testing-library/react";
import { vi } from "vitest";
import { getMaterials, type Material } from "../../api/cabinet";
import { getDocument, listDocuments } from "../../api/documents";
import type { UploadedDocument } from "../../api/types";
import { uninstallTelegram } from "../../telegram/fakeTelegram";
import { answer, DETAILS, DOCUMENT, FILE, material } from "./materialsTestSupport";
import { MaterialsPage } from "./MaterialsPage";

// Раздел «Материалы» на экране проверок. Запросы подставляет сам файл проверок (vi.mock действует только из него).

export const LINK = material();
export const toast = vi.fn();
export const unauthorized = vi.fn();

export function open({ materials = [LINK, FILE], documents = [DOCUMENT], isAdmin = true, onOpenCard }: {
  materials?: Material[]; documents?: UploadedDocument[]; isAdmin?: boolean; onOpenCard?: (id: number) => void;
} = {}) {
  vi.mocked(getMaterials).mockResolvedValue(answer(materials));
  vi.mocked(listDocuments).mockResolvedValue({ ok: true, documents });
  render(<MaterialsPage isAdmin={isAdmin} onUnauthorized={unauthorized} showToast={toast} onOpenCard={onOpenCard} />);
  return screen.findByRole("list", { name: "Материалы" });
}

export const names = (list: HTMLElement) => [...list.querySelectorAll(".mlName")].map((one) => one.textContent);
export const row = (list: HTMLElement, name: string) => within(list).getByText(name).closest("button")!;
export const reading = () => screen.getByRole("region", { name: "Выбранный материал" });
// Ответ «Разметки»: подпись, значение и уточнение каждой ячейки.
export const marks = () => [...reading().querySelectorAll(".mlPass")[0].children].map((cell) => [...cell.querySelectorAll("dt, b, small")].map((one) => one.textContent));

export function prepare() {
  vi.resetAllMocks();
  vi.mocked(getDocument).mockResolvedValue(DETAILS);
  window.scrollTo = vi.fn() as never;
}

export function clean() {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  uninstallTelegram();
}
