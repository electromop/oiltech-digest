import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { getMaintenanceStatus, runMaintenanceCleanup } from "../../api/maintenance";
import type { MaintenanceStatus } from "../../api/types";
import { ConfirmHost } from "../shared/confirm";
import { MaintenancePage } from "./MaintenancePage";

vi.mock("../../api/maintenance", () => ({
  getMaintenanceStatus: vi.fn(),
  getReadinessBenchmark: vi.fn(),
  runMaintenanceCleanup: vi.fn(),
}));

const STATUS = {
  expired_sessions: 4,
  stale_running_jobs: 0,
  cleanup_candidates: { background_jobs: 120, export_jobs: 3 },
  retention: { background_job_days: 30, export_job_days: 45, stale_minutes: 60 },
  external_queues: { totals: { queued: 0, running: 0, failed: 0, expired_leases: 0 }, queues: [], consumers: [], alerts: [] },
} as unknown as MaintenanceStatus;

describe("экран «Обслуживание»", () => {
  afterEach(() => vi.clearAllMocks());

  it("очистка необратима и запускается только после подтверждения со сроками", async () => {
    vi.mocked(getMaintenanceStatus).mockResolvedValue(STATUS);
    vi.mocked(runMaintenanceCleanup).mockResolvedValue({ ok: true, result: { expired_sessions: 4, background_jobs: 90,
      export_jobs: 3 } } as unknown as Awaited<ReturnType<typeof runMaintenanceCleanup>>);
    const user = userEvent.setup();
    render(<><MaintenancePage onUnauthorized={() => {}} showToast={() => {}} /><ConfirmHost /></>);
    await waitFor(() => expect(screen.queryByText("Загружаем статус обслуживания…")).not.toBeInTheDocument());

    await user.type(screen.getByLabelText("Хранение фоновых задач, дней"), "60");
    await user.click(screen.getByRole("button", { name: "Запустить очистку" }));
    const dialog = screen.getByRole("dialog", { name: "Запустить очистку?" });
    expect(dialog).toHaveTextContent("завершённые фоновые задачи старше 60 дн., задачи экспорта старше 45 дн.");
    expect(dialog).toHaveTextContent("Вернуть их нельзя.");
    await user.click(within(dialog).getByRole("button", { name: "Отмена" }));
    expect(runMaintenanceCleanup).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Запустить очистку" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Удалить старые записи" }));
    await waitFor(() => expect(runMaintenanceCleanup).toHaveBeenCalledWith({ background_job_days: 60, export_job_days: 45 }));
    expect(await screen.findByText("Фоновые задачи: 90")).toBeInTheDocument();
  });

  it.each(["90 дней", "1,5", "0", "-5", "1e9"])("срок «%s» не уходит на сервер и не попадает в вопрос", async (text) => {
    vi.mocked(getMaintenanceStatus).mockResolvedValue(STATUS);
    const showToast = vi.fn();
    const user = userEvent.setup();
    render(<><MaintenancePage onUnauthorized={() => {}} showToast={showToast} /><ConfirmHost /></>);
    await waitFor(() => expect(screen.queryByText("Загружаем статус обслуживания…")).not.toBeInTheDocument());

    await user.type(screen.getByLabelText("Хранение фоновых задач, дней"), text);
    await user.click(screen.getByRole("button", { name: "Запустить очистку" }));

    expect(screen.queryByRole("dialog", { name: "Запустить очистку?" })).not.toBeInTheDocument();
    expect(showToast).toHaveBeenCalledWith("Срок хранения это целое число дней от 1 до 3650", "error");
    expect(runMaintenanceCleanup).not.toHaveBeenCalled();
  });

  it("статус не загрузился: экран не утверждает, что сигналов нет, и очистку не запускает", async () => {
    vi.mocked(getMaintenanceStatus).mockRejectedValue(new Error("Сервер недоступен"));
    const showToast = vi.fn();
    const user = userEvent.setup();
    render(<><MaintenancePage onUnauthorized={() => {}} showToast={showToast} /><ConfirmHost /></>);

    expect(await screen.findByText("Последний сигнал: нет данных")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Запустить очистку" }));
    expect(showToast).toHaveBeenLastCalledWith("Сроки хранения ещё не загружены. Нажмите «Обновить»", "error");
    expect(runMaintenanceCleanup).not.toHaveBeenCalled();
  });
});
