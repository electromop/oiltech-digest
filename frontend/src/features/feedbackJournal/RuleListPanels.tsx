import type { JournalEntry, JournalOverview, WeekSummary } from "../../api/feedbackJournal";
import { formatMoment } from "./JournalEntryCard";

// Недельный список правил агентов (ОС v2). Вкладка «Изменение правил агентов»: когда следующий срез, сколько разметок
// к нему накопилось, номер последнего списка, расход контура и свёрнутые кандидаты, которых недельное сведение не
// взяло (отклонил агент ОС или код, с причиной). Вкладка «История»: итог недели (срезы, согласовано, отклонено,
// перенесено) и отклонённые смыслы с «Вернуть в предложения» у администратора.

export const RULE_KIND_LABELS: Record<string, string> = {
  new: "Добавить",
  refine: "Уточнить",
  merge: "Свести",
  remove: "Снять",
};

const SLICE_STATUS: Record<string, string> = {
  done: "выполнен", running: "идёт", postponed: "отложен потолком расходов", failed: "не выполнен",
};

export function WeeklyListPanel({ overview }: { overview: JournalOverview | null }) {
  if (!overview) return null;
  const list = overview.rule_list;
  const last = overview.slices[0];
  return (
    <section className="panel" aria-label="Недельный список">
      <div className="panelHeader"><h2>Недельный список</h2></div>
      <div className="journalOverview">
        <p>Следующий срез по расписанию: {formatMoment(overview.next_slice_at)} (МСК). Разметок к нему:{" "}
          {overview.markups_waiting ?? 0}.</p>
        {list ? (
          <p className="metaText">
            Список среза №{list.slice_id}{list.at ? ` от ${formatMoment(list.at)}` : ""}: разметок {list.markups}, из
            них новых {list.new_markups}; перенесено из прошлого списка {list.carried}.
          </p>
        ) : <p className="metaText">Недельного списка ещё не было.</p>}
        {last && last.id !== list?.slice_id ? (
          <p className="metaText">Последний срез №{last.id}: {SLICE_STATUS[last.status] ?? last.status}
            {last.note ? `; ${last.note}` : ""}.</p>
        ) : null}
        <p className="metaText">
          Расход контура ОС в этом месяце: ${overview.month_spend_usd.toFixed(2)} из ${overview.ceiling_usd.toFixed(2)}.
        </p>
        {overview.warning ? <div className="documentAlert warn" role="alert">{overview.warning}</div> : null}
      </div>
      {list?.rejected.length ? (
        <details className="journalDetails">
          <summary>Не вошло в список: {list.rejected.length}</summary>
          <ul className="journalLines" aria-label="Отклонённые кандидаты">
            {list.rejected.map((one, index) => (
              <li key={`${one.agent}-${index}`}>
                <span className="metaText">{one.agent_label} · {one.step_label}: </span>
                {one.text || "без текста"}
                <span className="metaText"> · {one.source === "agent" ? "отклонил агент ОС" : "отброшено проверкой"}:
                  {" "}{one.reason}</span>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}

// Предложения списка по агентам: заголовок агента и его предложения (порядок агентов по первому предложению).
export function byAgent(entries: JournalEntry[]): Array<{ label: string; entries: JournalEntry[] }> {
  const groups: Array<{ label: string; entries: JournalEntry[] }> = [];
  for (const entry of entries) {
    const label = entry.rule?.agent_label ?? entry.set_agent_label ?? "Прочее";
    const found = groups.find((group) => group.label === label);
    if (found) found.entries.push(entry);
    else groups.push({ label, entries: [entry] });
  }
  return groups;
}

export function WeekHistoryPanel({ summary, isAdmin, busy, onReturn }: {
  summary: WeekSummary | null;
  isAdmin: boolean;
  busy: boolean;
  onReturn: (meaningId: number) => void;
}) {
  if (!summary) return null;
  const { decisions } = summary;
  return (
    <section className="panel" aria-label="Итог недели">
      <div className="panelHeader"><h2>Итог недели</h2></div>
      <p>
        Согласовано: {decisions.approved} · отклонено: {decisions.dismissed} · перенесено в следующий список:{" "}
        {decisions.carried}
      </p>
      {summary.slices.length ? (
        <ul className="journalLines" aria-label="Срезы недели">
          {summary.slices.map((one) => (
            <li key={one.id}>
              Срез №{one.id} от {formatMoment(one.at)}: {SLICE_STATUS[one.status] ?? one.status}, разметок{" "}
              {one.markups}, предложений {one.proposals}, не вошло {one.rejected}
              {one.note && one.status !== "done" ? <span className="metaText"> · {one.note}</span> : null}
            </li>
          ))}
        </ul>
      ) : <p className="metaText">Срезов за неделю не было.</p>}
      <h3 className="journalLabel">Отклонённые смыслы</h3>
      {summary.meanings.length ? (
        <ul className="journalLines" aria-label="Отклонённые смыслы">
          {summary.meanings.map((meaning) => (
            <li key={meaning.id}>
              <span className="metaText">{meaning.rule.agent_label} · {meaning.rule.step_label}: </span>
              {meaning.rule.text}
              <span className="metaText">
                {" "}· {meaning.author ?? "без имени"}, {formatMoment(meaning.at)}
                {meaning.returned_at ? ` · возвращено ${formatMoment(meaning.returned_at)}` : ""}
              </span>
              {isAdmin && meaning.can_return ? (
                <button type="button" className="ghostButton compactButton" disabled={busy}
                  onClick={() => onReturn(meaning.id)}>
                  Вернуть в предложения
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : <p className="metaText">Отклонённых смыслов нет.</p>}
    </section>
  );
}
