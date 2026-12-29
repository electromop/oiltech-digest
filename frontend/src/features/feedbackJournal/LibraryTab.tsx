import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getLibrary, offerRule, removeRule, restoreRule, type LibraryRule, type ShortRule } from "../../api/feedbackJournal";
import { askConfirm } from "../shared/confirm";
import { ErrorState, LoadingState, failureOf } from "../shared/ScreenState";
import { BasisLink } from "./cards";
import type { Tone } from "./Chip";
import { Icon, type IconName } from "./icons";
import { AGENTS, agentOf } from "./lanes";
import { Overview, Shares } from "./Overview";
import { Marked, matches } from "./textSearch";
import { Stale } from "./Stale";
import { SearchField, Toolbar } from "./Toolbar";
import { count, dayMonth, plural } from "./wording";

// «История правил»: одна задача, найти старое правило и убрать его или вернуть. Каждое правило один раз, строкой, с одной
// кнопкой. Агент слушается сразу, прежние карточки не меняются.

type Bucket = "acting" | "removed" | "rejected" | "missed";
// offered: правило только что вернули в предложения, из истории на сервере оно ушло, а строка остаётся под рукой.
type Row = LibraryRule & { offered?: boolean };
const BUCKETS: Array<{ key: Bucket; title: string; icon: IconName; tone: Tone }> = [
  { key: "acting", title: "Действуют", icon: "check", tone: "ok" },
  { key: "removed", title: "Убраны", icon: "back", tone: "muted" },
  { key: "rejected", title: "Отклонены", icon: "cross", tone: "muted" },
  { key: "missed", title: "Не решили в срок", icon: "clock", tone: "warn" },
];
const bucket = (rule: LibraryRule): Bucket => (rule.status === "replaced" ? "removed" : rule.status);
const keyOf = (rule: LibraryRule) => `${rule.agent}:${rule.text}`;
const day = (iso: string | null) => (iso ? dayMonth(iso) : "");

function story(rule: Row): [string, string] {
  if (rule.offered) return ["Снова в предложениях", "проверим, если будут новые отметки с той же ошибкой"];
  const acted = rule.since ? `, действовало с ${day(rule.since)}` : "";
  switch (rule.status) {
    case "acting": return ["Действует", `с ${day(rule.since)}`];
    case "removed": return ["Убрано", rule.until ? `${day(rule.until)}${acted}` : acted.slice(2)];
    case "replaced": return ["Заменено новым", `${day(rule.until)}${acted}`];
    case "rejected": return ["Отклонено", day(rule.until)];
    default: return ["Не решили в срок", rule.proposed_at ? `предложили ${day(rule.proposed_at)}` : ""];
  }
}

export function LibraryTab({ watched, onChanged, onError, showToast }: {
  // Агенты, о сдвиге которых ждёт предупреждение: новая версия их правил его закроет.
  watched: Set<string>;
  // Правило убрали, вернули или предложили снова: числа и ленты перечитать.
  onChanged: () => Promise<void>;
  onError: (error: unknown) => void;
  showToast: (text: string) => void;
}) {
  const [rules, setRules] = useState<Row[] | null>(null);
  const [failed, setFailed] = useState<{ offline: boolean } | null>(null);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<Bucket | null>(null);
  const [agent, setAgent] = useState("");
  const [touched, setTouched] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const request = useRef(0);

  // После нажатия строка остаётся на своём месте, хотя её состояние уже другое: иначе список прыгал бы под рукой.
  const load = useCallback(async () => {
    const number = ++request.current;
    try {
      const found = (await getLibrary()).rules;
      if (number !== request.current) return;
      setFailed(null);
      setRules((before) => {
        if (!before) return found;
        const fresh = new Map(found.map((rule) => [keyOf(rule), rule]));
        const kept = before.map((rule): Row => fresh.get(keyOf(rule)) ?? { ...rule, offered: true });
        const known = new Set(before.map(keyOf));
        return [...found.filter((rule) => !known.has(keyOf(rule))), ...kept];
      });
    } catch (error) {
      if (number !== request.current) return;
      setFailed({ offline: failureOf(error) === "offline" });
      onError(error);
    }
  }, [onError]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => () => { request.current += 1; }, []);

  const byAgent = useMemo(() => (rules ?? []).filter((rule) => (!agent || rule.agent === agent)
    && matches(query.replace(/[#№]/g, ""), rule.name, rule.text, agentOf(rule.agent).name)), [rules, agent, query]);
  // Только что нажатая строка остаётся и при включённой плашке: иначе она исчезала бы из-под руки.
  const found = byAgent.filter((rule) => !status || bucket(rule) === status || touched.has(keyOf(rule)));
  const size = (key: Bucket) => byAgent.filter((rule) => !rule.offered && bucket(rule) === key).length;

  async function press(rule: Row) {
    if (busy || rule.offered) return;
    const { name } = agentOf(rule.agent);
    const closed = watched.has(rule.agent) ? ". Предупреждение о его сдвиге закрыто" : "";
    if (rule.can_restore && rule.displaces.length) {
      const names = (list: ShortRule[]) => list.map((one) => `«${one.name ?? one.text}»`).join(", ");
      const leave = rule.displaces.length > 1 ? ["действуют", "эти правила перестанут"] : ["действует", "это правило перестанет"];
      const ok = await askConfirm(`Вместо него сейчас ${leave[0]} ${names(rule.displaces)}, ${leave[1]} действовать.${
        rule.returns_with.length ? ` Вместе с прежним ${rule.returns_with.length > 1 ? "вернутся" : "вернётся"} ${names(rule.returns_with)}.`
          : ""} Передумать можно здесь же.`,
        { title: "Вернуть прежнее правило?", confirm: "Вернуть" });
      if (!ok) return;
    }
    setBusy(true);
    try {
      if (rule.can_remove) {
        await removeRule(rule.rule_id!);
        showToast(`Правило убрано, агент ${name} его больше не применяет${closed}`);
      } else if (rule.can_restore) {
        await restoreRule(rule.rule_id!, rule.displaces.map((one) => one.rule_id));
        showToast(`Правило вернулось, агент ${name} снова его применяет${closed}`);
      } else {
        await offerRule(rule.proposal_id!);
        showToast("Правило снова в предложениях. Разбор проверит его, если появятся новые отметки с той же ошибкой");
      }
      setTouched((now) => new Set(now).add(keyOf(rule)));
    } catch (error) {
      onError(error);
    }
    await Promise.all([load(), onChanged()]);
    setBusy(false);
  }

  if (!rules) {
    return failed ? <ErrorState what="правила" offline={failed.offline} onRetry={() => void load()} />
      : <LoadingState label="Загружаем правила" onRetry={() => void load()} />;
  }
  if (!rules.length) return <p className="fdNone">Правил ещё не было. Первые предложит еженедельный разбор отметок.</p>;
  const acting = rules.filter((rule) => !rule.offered && rule.status === "acting").length;
  const agents = Object.entries(AGENTS).filter(([key]) => rules.some((rule) => rule.agent === key));
  return (
    <div className="fdStack">
      {failed ? <Stale what="правила" onRetry={() => void load()} /> : null}
      <Overview number={rules.length} label={plural(rules.length, "правило за всё время", "правила за всё время", "правил за всё время")}
        lead="Любое можно убрать или вернуть" note="Агент послушается сразу, прежние карточки не изменятся."
        strip={<Shares title={`Действуют ${acting} из ${rules.length}`}
          parts={BUCKETS.map((one) => ({ ...one, count: size(one.key), dim: Boolean(status && status !== one.key) }))} />}
        tilesLabel="Состояние правила" value={status} onPick={setStatus} tiles={BUCKETS.map((one) => ({ ...one, count: size(one.key) }))} />
      <div className="fdFilters">
        <SearchField value={query} onChange={setQuery} autoFocus placeholder="Найти правило по словам, например «бурение»" label="Найти правило" />
        <Toolbar label="Агент" className="fdSwitch ruAgents">
          <button type="button" aria-pressed={!agent} onClick={() => setAgent("")}>Все агенты</button>
          {agents.map(([key, one]) => (
            <button key={key} type="button" aria-pressed={agent === key} onClick={() => setAgent(agent === key ? "" : key)}>
              <Icon name={one.icon} size={16} />{one.name}
            </button>
          ))}
        </Toolbar>
      </div>
      {query.trim() ? (
        <p className="fdFound" role="status">
          {plural(found.length, "Нашлось", "Нашлись", "Нашлось")} {count(found.length, "правило", "правила", "правил")}
        </p>
      ) : null}
      <ul className="ruRows">
        {found.map((rule) => {
          const [state, since] = story(rule);
          const label = rule.can_remove ? "Убрать" : rule.can_restore ? "Вернуть" : rule.can_offer ? "В предложения" : null;
          return (
            <li key={keyOf(rule)} className={`ruRow ruRow-${rule.offered ? "offered" : bucket(rule)}`}>
              <p className="ruAgent"><span className="lnIcon"><Icon name={agentOf(rule.agent).icon} size={22} /></span>
                <span><b>{agentOf(rule.agent).name}</b><small>{rule.step_label}</small></span></p>
              <div className="ruText">
                {rule.name ? <h2><Marked text={rule.name} query={query} /></h2> : null}
                <p><Marked text={rule.text} query={query} /></p>
                <BasisLink marks={rule.event_ids} quotes={rule.quotes} title={`Откуда правило «${rule.name ?? rule.text}»`} />
                {rule.reason ? <small>Согласовали с причиной «{rule.reason}»</small> : null}
              </div>
              <p className="ruState"><b>{state}</b><span>{since}</span></p>
              {label ? (
                <button type="button" aria-disabled={busy || rule.offered || undefined} aria-label={`${label} правило «${rule.name ?? rule.text}»`}
                  className={`ghostButton${rule.can_remove ? " dangerButton" : ""}`} onClick={() => void press(rule)}>{label}</button>
              ) : null}
            </li>
          );
        })}
      </ul>
      {found.length ? null : <p className="fdNone">Такого правила нет. Попробуйте одно слово или другого агента.</p>}
    </div>
  );
}
