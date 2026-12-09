import { useEffect, useState } from "react";
import { getInterestSummary } from "../../api/cabinet";
import type { InterestAverage, InterestSummary } from "../../api/cabinet";
import { ColumnChart, LineChart } from "./charts";
import { ErrorState, LoadingState, failureOf, type LoadFailure } from "../../cabinet/ScreenState";

// Раздел «Интерес» (только администратору): кто заходил и что делал по неделям, действия по видам, по обществам, до и
// после запуска кабинета. Действия (обратная связь, «в дайджест», материалы) считаются и до запуска, по их записям;
// просмотры и место (кабинет, сайт, бот) только с запуска.

const PLACE_LABELS: Record<string, string> = { cabinet: "Кабинет", site: "Сайт", bot: "Бот" };
const PLACE_COLORS: Record<string, string> = { cabinet: "var(--viz-s1)", site: "var(--viz-s2)", bot: "var(--viz-s3)" };
const ACTIONS = ["feedback_saved", "digest_mark", "material_sent"] as const;

function weekLabel(week: string): string {
  const date = new Date(`${week}T00:00:00`);
  return Number.isNaN(date.getTime()) ? week : date.toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
}

const count = (value: number | null) => (value == null ? "—" : String(Math.round(value)));

function Average({ title, value }: { title: string; value: InterestAverage }) {
  if (!value.weeks) return <p className="metaText">{title}: недель нет</p>;
  return (
    <p>
      <strong>{title}</strong> ({value.weeks} нед., в среднем за неделю): людей {value.people ?? 0}, обратная связь{" "}
      {value.feedback_saved ?? 0}, «в дайджест» {value.digest_mark ?? 0}, материалы {value.material_sent ?? 0}
    </p>
  );
}

export function InterestPanel({ onError }: { onError: (error: unknown) => void }) {
  const [data, setData] = useState<InterestSummary | null>(null);
  const [failed, setFailed] = useState<LoadFailure>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    setFailed(null);
    getInterestSummary(12).then(setData).catch((error) => {
      if ((error as { status?: number } | null)?.status === 401) onError(error);
      else setFailed(failureOf(error));
    });
  }, [attempt]);

  if (!data) {
    return (
      <section className="panel" aria-labelledby="interest-heading">
        <div className="panelHeader"><h3 id="interest-heading">Интерес</h3></div>
        {failed ? (
          <ErrorState what="данные интереса" offline={failed === "offline"} onRetry={() => setAttempt((value) => value + 1)} />
        ) : (
          <LoadingState label="Считаем интерес" onRetry={() => setAttempt((value) => value + 1)} />
        )}
      </section>
    );
  }
  const categories = data.weeks.map((week) => ({ key: week.week, label: weekLabel(week.week) }));
  const places = Object.keys(PLACE_LABELS);
  const kinds = Object.keys(data.kinds).filter((kind) => data.weeks.some((week) => week.kinds[kind]));
  return (
    <section className="panel" aria-labelledby="interest-heading">
      <div className="panelHeader">
        <h3 id="interest-heading">Интерес</h3>
        <div className="statusPill">
          {data.launch_date ? `Кабинет запущен ${new Date(data.launch_date).toLocaleDateString("ru-RU")}` : "Кабинет ещё не запущен"}
        </div>
      </div>
      <LineChart
        title="Люди за неделю"
        categories={categories}
        series={[{ key: "people", label: "Люди", color: "var(--viz-s1)", values: data.weeks.map((week) => week.people) }]}
        format={count}
        integerAxis
      />
      <ColumnChart
        title="Действия по неделям: обратная связь, «в дайджест», материалы"
        categories={categories}
        series={ACTIONS.map((kind, index) => ({
          key: kind, label: data.kinds[kind], color: `var(--viz-s${index + 1})`,
          values: data.weeks.map((week) => week.kinds[kind] ?? 0),
        }))}
        format={count}
        integerAxis
      />
      <ColumnChart
        title="Где действовали (с запуска кабинета)"
        categories={categories}
        series={places.map((place) => ({
          key: place, label: PLACE_LABELS[place], color: PLACE_COLORS[place],
          values: data.weeks.map((week) => week.places[place] ?? 0),
        }))}
        format={count}
        integerAxis
      />
      {data.before_after ? (
        <div className="settingsStack">
          <Average title="4 недели до запуска" value={data.before_after.before} />
          <Average title="4 недели после запуска" value={data.before_after.after} />
        </div>
      ) : null}
      <div className="benchmarkTable statsTable">
        <div className="benchmarkRow statsUserRow benchmarkHead">
          <span>Действие</span>
          {data.weeks.slice(-4).map((week) => <span key={week.week}>{weekLabel(week.week)}</span>)}
        </div>
        {kinds.map((kind) => (
          <div className="benchmarkRow statsUserRow" key={kind}>
            <span>{data.kinds[kind]}</span>
            {data.weeks.slice(-4).map((week) => <span key={week.week}>{week.kinds[kind] ?? 0}</span>)}
          </div>
        ))}
      </div>
      <h4>По обществам, последние 4 недели</h4>
      {data.societies.length ? (
        <div className="benchmarkTable statsTable">
          <div className="benchmarkRow statsUserRow benchmarkHead">
            <span>Общество</span><span>Люди</span><span>Действия</span>
          </div>
          {data.societies.map((row) => (
            <div className="benchmarkRow statsUserRow" key={row.society}>
              <span>{row.society}</span><span>{row.people}</span><span>{row.actions}</span>
            </div>
          ))}
        </div>
      ) : (
        <div className="emptyState">За 4 недели действий нет.</div>
      )}
    </section>
  );
}
