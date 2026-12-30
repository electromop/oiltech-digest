import { render, screen, within } from "@testing-library/react";
import { vi } from "vitest";
import { IndustryEventsPage } from "./IndustryEventsPage";

// Как тесты раздела «Конференции» открывают экран и находят на нём вкладки, месяцы и мероприятия.

export function open(props: Partial<Parameters<typeof IndustryEventsPage>[0]> = {}) {
  const toast = vi.fn();
  const signedOut = vi.fn();
  render(<IndustryEventsPage email="anna@example.test" onUnauthorized={signedOut} showToast={toast} {...props} />);
  return { toast, signedOut };
}

export const tab = (name: RegExp) => screen.getByRole("tab", { name });
export const loaded = () => screen.findByRole("tab", { name: /^Впереди/ });
// Полоски месяцев: имя месяца стоит первым в заголовке, за ним мероприятия и их число.
const bars = () => screen.queryAllByRole("heading", { level: 3 }).filter((one) => within(one).queryByRole("button", { expanded: false })
  ?? within(one).queryByRole("button", { expanded: true }));
export const months = () => bars().map((one) => one.querySelector("strong")?.textContent);
export const month = (name: RegExp) => within(bars().find((one) => name.test(one.textContent ?? ""))!).getByRole("button");
export const card = (name: string) => screen.getByRole("heading", { level: 4, name }).closest("li") as HTMLElement;
export const field = (row: HTMLElement, label: string) => within(row).getByText(label).nextElementSibling?.textContent;
