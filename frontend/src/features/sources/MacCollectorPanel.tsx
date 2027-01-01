import { useEffect, useState } from "react";
import { issueMacKey, type MacArticle, type MacOverview, macOverview, type MacSite, pauseMac, revokeMacKey } from "../../api/macCollector";
import { formatMoment } from "../exchangeJournal/moment";
import { formatDay, pluralWord } from "../signals/signalCardFormat";
import styles from "./MacCollector.module.css";

type Props = {
  onError: (error: unknown, fallback: string) => void;
  showToast: (text: string, tone?: "default" | "error") => void;
};

// «warn»: сбор не начат или выключен, «bad»: сайт или компьютер не отвечает.
type Line = { text: string; tone: "fresh" | "quiet" | "warn" | "bad" };

// «30.12.2026 в 20:00».
const moment = (value: string) => formatMoment(value).replace(", ", " в ");

const fresh = (count: number) => `${count} ${pluralWord(count, "новая статья", "новые статьи", "новых статей")}`;

const FATES: Record<MacArticle["state"], string> = { feed: "в ленте", waiting: "на отборе", out: "не взята" };

export function macSiteResult(site: MacSite): Line {
  if (site.trouble) return { text: site.trouble, tone: "bad" };
  if (site.added) return { text: fresh(site.added), tone: "fresh" };
  return { text: site.seen ? "нового нет" : "ещё не открывали", tone: "quiet" };
}

// «a, b и c».
const listed = (words: string[]) => [words.slice(0, -1).join(", "), words[words.length - 1]].filter(Boolean).join(" и ");

// Что написать в свёрнутой строке: работает ли сбор и что он принёс в последний раз.
export function macState(data: MacOverview): Line {
  if (!data.key) return { text: "Ключ программе не выдан", tone: "warn" };
  if (data.key.paused_at) return { text: "Выключен", tone: "warn" };
  if (!data.last) return { text: "Программа ещё ни разу не собирала", tone: "warn" };
  if (data.last.running) return { text: `Идёт сбор, ${data.last.added ? fresh(data.last.added) : "нового пока нет"}`, tone: "quiet" };
  const last = `последний сбор ${moment(data.last.started_at)}, ${data.last.added ? fresh(data.last.added) : "нового нет"}`;
  if (data.stale) return { text: `Больше трёх дней без новостей, ${last}`, tone: "bad" };
  const failed = data.sites.filter((site) => site.trouble).map((site) => site.host);
  return failed.length ? { text: `П${last.slice(1)}, сбой на ${listed(failed)}`, tone: "bad" } : { text: `Работает, ${last}`, tone: "quiet" };
}

// Сайты, которые отказывают серверу, открывает программа «Добор новостей» на Mac. Здесь видно, что она принесла и чем кончился
// сбор; здесь же её выключают и отзывают ключ, если компьютер потерян. Блок видит только тот, у кого стоит программа
// (user.mac_collector).
export function MacCollectorPanel({ onError, showToast }: Props) {
  const [data, setData] = useState<MacOverview | null>(null);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    macOverview().then(setData, (error) => onError(error, "Не удалось загрузить сбор с Mac"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!data) return null;
  const state = macState(data);
  const paused = Boolean(data.key?.paused_at);

  async function act(action: () => Promise<unknown>, done: string, fallback: string) {
    try {
      setBusy(true);
      await action();
      setData(await macOverview());
      showToast(done);
    } catch (error) {
      onError(error, fallback);
    } finally {
      setBusy(false);
    }
  }

  function issue() {
    if (data?.key && !window.confirm("Прежний ключ сразу перестанет действовать, программу на Mac нужно будет открыть с новым. Выдать новый ключ?")) return;
    void act(async () => setKey((await issueMacKey()).key), "Ключ выдан, скопируйте его в программу", "Не удалось выдать ключ");
  }

  function revoke() {
    if (!window.confirm("Программа на Mac перестанет приносить страницы, пока вы не выдадите новый ключ. Отозвать ключ?")) return;
    setKey("");
    void act(revokeMacKey, "Ключ отозван", "Не удалось отозвать ключ");
  }

  return (
    // Раскрыт сам, пока ключа нет и пока показан новый: его показывают один раз.
    <details className={`panel ${styles.panel}`} open={!data.key || Boolean(key) || undefined}>
      <summary className={styles.summary}>
        <span className={styles.title}>Сбор с Mac</span>
        <span className={styles[state.tone]}>{state.text}</span>
      </summary>
      <div className={styles.body}>
        {key ? (
          <div className={styles.key}>
            <label className="field">
              <span>Ключ показан один раз, вставьте его в окно программы</span>
              <input readOnly value={key} onFocus={(event) => event.target.select()} />
            </label>
            <button
              type="button"
              className="primaryButton"
              onClick={() => void navigator.clipboard.writeText(key).then(() => showToast("Ключ скопирован"))}
            >
              Скопировать
            </button>
          </div>
        ) : null}
        <ul className={styles.sites}>
          {data.sites.map((site) => {
            const result = macSiteResult(site);
            return (
              <li key={site.host} className={site.trouble ? styles.closed : site.added ? styles.gave : undefined}>
                <span className={styles.host}>{site.host}</span>
                <span className={styles[result.tone]}>{result.text}</span>
              </li>
            );
          })}
        </ul>
        {data.articles.length ? <Articles articles={data.articles} /> : null}
        <div className={styles.foot}>
          <p>
            Серверу эти сайты отказывают. Раз в день их обходит программа «Добор новостей» на Mac с включённым VPN
            {data.key?.last_seen_at ? `, на связи она была ${moment(data.key.last_seen_at)}` : ""}.
          </p>
          <div className={styles.actions}>
            {data.key ? (
              <button
                type="button"
                className="ghostButton"
                disabled={busy}
                onClick={() => void act(() => pauseMac(!paused), paused ? "Сбор с Mac включён" : "Сбор с Mac выключен", "Не удалось переключить сбор")}
              >
                {paused ? "Включить" : "Выключить"}
              </button>
            ) : null}
            <button type="button" className={data.key ? "ghostButton" : "primaryButton"} disabled={busy} onClick={issue}>
              {data.key ? "Выдать новый ключ" : "Выдать ключ"}
            </button>
            {data.key ? (
              <button type="button" className="dangerButton" disabled={busy} onClick={revoke}>
                Отозвать ключ
              </button>
            ) : null}
          </div>
        </div>
      </div>
    </details>
  );
}

function Articles({ articles }: { articles: MacArticle[] }) {
  return (
    <div className={styles.scroll}>
      <table className={`jobsTable ${styles.articles}`}>
        <thead>
          <tr>
            <th scope="col">Последние принесённые статьи</th>
            <th scope="col">Откуда</th>
            <th scope="col">Вышла</th>
            <th scope="col">На платформе</th>
          </tr>
        </thead>
        <tbody>
          {articles.map((article) => (
            <tr key={article.url}>
              <td>
                <a href={article.url} target="_blank" rel="noreferrer">{article.title}</a>
              </td>
              <td>{article.source}</td>
              <td>{formatDay(article.published_at)}</td>
              <td className={article.state === "feed" ? styles.taken : undefined}>{FATES[article.state]}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
