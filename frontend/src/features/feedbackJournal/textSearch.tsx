// Поиск по словам: регистр и «ё» не важны, найденное в тексте выделено; что поменялось между двумя текстами.

const flat = (text: string) => text.toLowerCase().replace(/ё/g, "е");

export const matches = (query: string, ...texts: Array<string | null | undefined>) => {
  const body = flat(texts.filter(Boolean).join(" "));
  return flat(query).trim().split(/\s+/).filter(Boolean).every((word) => body.includes(word));
};

export function Marked({ text, query }: { text: string; query: string }) {
  const words = query.trim().split(/\s+/).filter((word) => word.length > 1)
    .map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/[её]/gi, "[её]"));
  if (!words.length) return <>{text}</>;
  return <>{text.split(new RegExp(`(${words.join("|")})`, "gi")).map((piece, index) => (index % 2 ? <mark key={index}>{piece}</mark> : piece))}</>;
}

// Кусок текста вокруг первого найденного слова: видно, почему решение попало в поиск.
export function snippet(query: string, texts: Array<string | null | undefined>): string | null {
  const word = flat(query).trim().split(/\s+/)[0];
  if (!word) return null;
  for (const text of texts) {
    const at = text ? flat(text).indexOf(word) : -1;
    if (!text || at < 0) continue;
    const from = at < 24 ? 0 : text.lastIndexOf(" ", at - 14) + 1;
    return `${from ? "…" : ""}${text.slice(from)}`;
  }
  return null;
}

// Что поменялось в тексте: общие слова двух строк (наибольшая общая последовательность), остальное помечается.
export function wordDiff(before: string, after: string): { was: Array<[string, boolean]>; now: Array<[string, boolean]> } {
  const a = before.split(/\s+/).filter(Boolean);
  const b = after.split(/\s+/).filter(Boolean);
  const key = (word: string) => flat(word).replace(/[«»"(),.:;!?]/g, "");
  const size = a.map(() => new Array<number>(b.length + 1).fill(0)).concat([new Array<number>(b.length + 1).fill(0)]);
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      size[i][j] = key(a[i]) === key(b[j]) ? size[i + 1][j + 1] + 1 : Math.max(size[i + 1][j], size[i][j + 1]);
    }
  }
  const was: Array<[string, boolean]> = [];
  const now: Array<[string, boolean]> = [];
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && key(a[i]) === key(b[j])) {
      was.push([a[i], false]);
      now.push([b[j], false]);
      i += 1;
      j += 1;
    } else if (j >= b.length || (i < a.length && size[i + 1][j] >= size[i][j + 1])) {
      was.push([a[i], true]);
      i += 1;
    } else {
      now.push([b[j], true]);
      j += 1;
    }
  }
  return { was, now };
}
