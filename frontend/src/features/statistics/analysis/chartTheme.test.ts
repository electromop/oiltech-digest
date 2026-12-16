import { describe, expect, it } from "vitest";
import { escapeHtml, tipHtml } from "./chartTheme";

describe("подсказки графиков", () => {
  it("текст из данных (имена компаний, источников, тем) выводится как текст, а не разметка", () => {
    const html = tipHtml(`<img src=x onerror="alert(1)">`, [["<b>Компания</b>", "R&D \"Alpha\""]], "<script>x</script>");
    expect(html).not.toContain("<img");
    expect(html).not.toContain("<b>Компания");
    expect(html).not.toContain("<script>");
    expect(html).toContain("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;");
    expect(html).toContain("R&amp;D &quot;Alpha&quot;");
    expect(escapeHtml("'")).toBe("&#39;");
  });
});
