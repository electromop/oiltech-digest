import { afterEach, describe, expect, it } from "vitest";
import { initialScreenFromUrl } from "./screens";

describe("адрес экрана ?screen=", () => {
  afterEach(() => window.history.replaceState(null, "", "/"));

  it("экраны меню открываются по адресу: после обновления страницы экран тот же", () => {
    for (const id of ["statistics", "tags", "scoring", "company-parents", "societies", "users", "mine"]) {
      window.history.replaceState(null, "", `/?screen=${id}`);
      expect(initialScreenFromUrl()).toBe(id);
    }
  });

  it("незнакомый адрес и «Описание Компании» (экрана может не быть) ведут в «Бизнес-ленту»", () => {
    for (const id of ["company-description", "nope"]) {
      window.history.replaceState(null, "", `/?screen=${id}`);
      expect(initialScreenFromUrl()).toBe("business-feed");
    }
  });
});
