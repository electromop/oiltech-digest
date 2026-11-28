import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiFetch } from "./client";
import { getSignalSummary, listSignals } from "./signals";

vi.mock("./client", () => ({ apiFetch: vi.fn() }));

function sentTo(call: number) {
  return new URL(vi.mocked(apiFetch).mock.calls[call][0], "http://core.test");
}

// Адрес запроса витрины: способ сбора, несколько значений сразу, сервер принимает повторяемым параметром.
describe("адрес запроса витрины", () => {
  beforeEach(() => {
    vi.mocked(apiFetch).mockReset();
    vi.mocked(apiFetch).mockResolvedValue([]);
  });

  it("способ сбора: параметр collected_via на каждое значение, в списке и в сводке", async () => {
    await listSignals({ showcase: "business", collectedVia: ["rss", "telegram"] });
    await getSignalSummary({ collectedVia: ["radar"] });

    expect(sentTo(0).pathname).toBe("/api/signals");
    expect(sentTo(0).searchParams.getAll("collected_via")).toEqual(["rss", "telegram"]);
    expect(sentTo(0).searchParams.get("showcase")).toBe("business");
    expect(sentTo(1).pathname).toBe("/api/signals/summary");
    expect(sentTo(1).searchParams.getAll("collected_via")).toEqual(["radar"]);
  });

  it("ничего не выбрано: параметра нет", async () => {
    await listSignals({ collectedVia: [] });
    await getSignalSummary({});

    expect(sentTo(0).searchParams.has("collected_via")).toBe(false);
    expect(sentTo(1).search).toBe("");
  });
});
