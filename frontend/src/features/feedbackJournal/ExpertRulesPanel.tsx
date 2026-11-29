import { useState } from "react";
import type { ExpertRulesOverview } from "../../api/feedbackJournal";
import { formatMoment, RollbackConfirm } from "./JournalEntryCard";
import { ruleWhere } from "./RuleProposalView";

// Правила эксперта по агентам (#190, ADR 0007): действующая версия набора каждого агента, её правила и прежние версии.
// Видят все допущенные; откатить действующую версию к прежней может администратор (флаг can_rollback от сервера), с
// подтверждением: какие правила перестанут действовать (ОС v2).

type Props = {
  rules: ExpertRulesOverview | null;
  busy: boolean;
  onRollback: (actionId: number) => void;
};

export function ExpertRulesPanel({ rules, busy, onRollback }: Props) {
  const [asking, setAsking] = useState<string | null>(null);
  if (!rules) return null;
  const withRules = rules.agents.filter((agent) => agent.rules.length > 0);
  const without = rules.agents.filter((agent) => agent.rules.length === 0);
  return (
    <section className="panel" aria-label="Правила эксперта">
      <div className="panelHeader">
        <h2>Правила эксперта</h2>
      </div>
      <p className="metaText">
        Согласованные правила, которые платформа добавляет к инструкции агента при каждом вызове; не больше {rules.limit}{" "}
        у агента. Новое правило действует для новых сигналов, прошлые не пересчитываются.
      </p>
      {withRules.map((agent) => {
        const previous = agent.rollback?.to_version ?? agent.history.find((one) => one.current)?.previous_version ?? 0;
        const preview = agent.rollback ?? { agent_label: agent.label, from_version: agent.version, to_version: previous,
          stops: [] };
        return (
          <section key={agent.agent} className="ruleAgent" aria-label={`Правила: ${agent.label}`}>
            <h3 className="journalLabel">{agent.label}: версия {agent.version}, правил {agent.rules.length}</h3>
            <ol className="journalLines">
              {agent.rules.map((rule) => (
                <li key={rule.id}>
                  <span className="metaText">{ruleWhere(rule)}: </span>
                  {rule.text}
                  <span className="metaText"> · №{rule.id}, {rule.approved_by ?? "без имени"}, {formatMoment(rule.approved_at)}</span>
                </li>
              ))}
            </ol>
            {asking === agent.agent ? (
              <RollbackConfirm preview={preview} busy={busy} onCancel={() => setAsking(null)}
                onConfirm={() => { setAsking(null); onRollback(Number(agent.action_id)); }} />
            ) : null}
            {rules.can_rollback && agent.action_id && asking !== agent.agent ? (
              <button type="button" className="ghostButton compactButton dangerButton" disabled={busy}
                onClick={() => setAsking(agent.agent)}>
                Откатить к версии {previous}
              </button>
            ) : null}
          </section>
        );
      })}
      {without.length ? (
        <p className="metaText">Правил нет: {without.map((agent) => agent.label).join(", ")}.</p>
      ) : null}
    </section>
  );
}
