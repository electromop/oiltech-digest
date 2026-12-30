import type { Material } from "../../api/cabinet";
import type { UploadedDocument } from "../../api/types";
import { formatSize } from "../documents/documentUtils";
import type { IconName } from "../feedbackJournal/icons";

// Запись раздела: материал коллеги или документ с разбором. Разметка у обеих одна и отвечает на два вопроса: что это и
// откуда пришло.

export type Entry = { key: string; at: string; title: string } & (
  | { type: "material"; material: Material }
  | { type: "document"; document: UploadedDocument }
);

export type What = { icon: IconName; label: string; detail: string };
// phrase: продолжение «Ссылка …» в списке: «Ссылка через Telegram».
export type Origin = What & { tone: "telegram" | "site" | "upload"; phrase: string };

const upper = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
const extension = (name: string | null) => (name?.match(/\.([a-z]{3,4})$/i)?.[1] ?? "файл").toUpperCase();
const documentTitle = (name: string) => name.replace(/\.(pdf|docx|pptx)$/i, "").replace(/_/g, " ").replace(/\((\d+) pgs\)/, "($1 стр.)");

// Имя сайта, как его написал человек: разбор адреса браузером превратил бы «минэнерго.рф» в «xn--…».
const siteOf = (url: string) => url.replace(/^https?:\/\/(www\.)?/i, "").split(/[/?#]/)[0];

export function entriesOf(materials: Material[], documents: UploadedDocument[]): Entry[] {
  return [
    ...materials.map((material): Entry => ({ key: `m${material.id}`, type: "material", at: material.created_at ?? "",
      title: upper(material.title), material })),
    ...documents.map((document): Entry => ({ key: `d${document.id}`, type: "document", at: document.created_at ?? "",
      title: upper(documentTitle(document.filename)), document })),
  ].sort((a, b) => b.at.localeCompare(a.at));
}

export function whatOf(entry: Entry): What {
  if (entry.type === "document") {
    return { icon: "report", label: "Документ", detail: `${extension(entry.document.filename)}, ${formatSize(entry.document.size_bytes)}` };
  }
  const { kind, url, file_name, file_size } = entry.material;
  if (kind === "link") return { icon: "link", label: "Ссылка", detail: url ? siteOf(url) : "" };
  if (kind === "file") return { icon: "file", label: "Файл", detail: `${extension(file_name)}, ${formatSize(file_size)}` };
  return { icon: "message", label: "Событие", detail: "своими словами" };
}

export function originOf(entry: Entry): Origin {
  if (entry.type === "document") return { icon: "upload", label: "Загрузка", detail: "видите только вы", tone: "upload", phrase: "с разбором" };
  return entry.material.origin === "bot" ? { icon: "send", label: "Telegram", detail: "через бота", tone: "telegram", phrase: "через Telegram" }
    : { icon: "screen", label: "Платформа", detail: "через форму", tone: "site", phrase: "через платформу" };
}
