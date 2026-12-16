import type { Stage, StatsAnalysis } from "../../../api/statsAnalysis";
import { formatInt, formatShare, share } from "../analytics";
import type { Drill } from "./drill";
import styles from "./analysis.module.css";

const WORDS: Record<Stage, string> = { arrived: "пришло", selected: "отобрано", rated: "оценено", digest: "в дайджесте" };

// Крупный вывод конвейера: пришло → отобрано → оценено → в дайджесте. Каждый этап открывает свои сигналы справа.
export function ConveyorLine({ analysis, onDrill }: { analysis: StatsAnalysis; onDrill: (drill: Drill) => void }) {
  const c = analysis.conveyor;
  const stages: { stage: Stage; value: number; part?: string }[] = [
    { stage: "arrived", value: c.arrived },
    { stage: "selected", value: c.selected, part: formatShare(share(c.selected, c.arrived)) },
    { stage: "rated", value: c.rated, part: formatShare(share(c.rated, c.selected)) },
    { stage: "digest", value: c.digest },
  ];
  return (
    <section className={styles.conveyor} aria-label="Вывод за период">
      <span className={styles.conveyorLead}>Вывод за период</span>
      <ol className={styles.conveyorSteps}>
        {stages.map((item, index) => (
          <li key={item.stage}>
            {index > 0 && <span className={styles.conveyorArrow} aria-hidden="true">→</span>}
            <button type="button" className={styles.conveyorStep} onClick={() => onDrill({ element: { stage: item.stage },
              title: `${WORDS[item.stage][0].toUpperCase()}${WORDS[item.stage].slice(1)} за период`,
              note: item.stage === "arrived" ? "весь поток за период, без фильтров" : undefined })}>
              {WORDS[item.stage]} <b>{formatInt(item.value)}</b>{item.part ? <span className={styles.conveyorPart}> ({item.part})</span> : null}
            </button>
          </li>
        ))}
      </ol>
      {analysis.filters.active && <p className={styles.conveyorNote}>«Пришло» считает весь поток за период, следующие этапы учитывают фильтры.</p>}
    </section>
  );
}
