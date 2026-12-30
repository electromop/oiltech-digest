import { describe, expect, it } from "vitest";
import { ApiError } from "../../api/client";
import { detailText } from "./documentUtils";

// Что увидит человек вместо ошибки: слова сервера, если они есть, иначе готовая подсказка.
describe("detailText", () => {
  const HINT = "Не удалось отправить. Проверьте связь";

  it.each([
    ["отказ сервера своими словами", new ApiError(422, JSON.stringify({ detail: "Нужна ссылка вида https://…" })), "Нужна ссылка вида https://…"],
    ["несколько ошибок полей", new ApiError(422, JSON.stringify({ detail: [{ msg: "нет заголовка" }, { msg: "нет оценки" }] })), "нет заголовка; нет оценки"],
    ["текст без JSON", new ApiError(503, "Сборка занята, повторите через минуту"), "Сборка занята, повторите через минуту"],
    ["обрыв связи в Chrome", new TypeError("Failed to fetch"), HINT],
    ["обрыв связи в Safari", new TypeError("Load failed"), HINT],
    ["страница шлюза вместо ответа", new ApiError(502, "<html><body>Bad Gateway</body></html>"), HINT],
    ["не ошибка", "что-то", HINT],
  ])("%s", (_, error, expected) => {
    expect(detailText(error, HINT)).toBe(expected);
  });
});
