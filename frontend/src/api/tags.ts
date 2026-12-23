import { apiFetch } from "./client";
import type { Tag } from "./types";

export function listTags() {
  return apiFetch<Tag[]>("/api/tags");
}

export function saveTags(items: Tag[]) {
  return apiFetch<{ ok: boolean; saved: number }>("/api/tags", {
    method: "PUT",
    body: JSON.stringify(items),
  });
}

// seen: каким тег был на экране (updated_at). Изменили его, пока висело окно подтверждения: сервер откажет.
export function deleteTag(tagId: number, seen?: string) {
  return apiFetch<{ ok: boolean }>(`/api/tags/${tagId}${seen ? `?seen=${encodeURIComponent(seen)}` : ""}`, {
    method: "DELETE",
  });
}
