import type { ReactNode } from "react";
import pageStyles from "../Statistics.module.css";
import { EChart } from "./EChart";
import type { Drill } from "./drill";
import type { ChartSpec } from "./signalCharts";
import styles from "./analysis.module.css";

type Props = {
  title: string;
  meta?: string;
  spec: ChartSpec;
  onDrill: (drill: Drill) => void;
  legend?: ReactNode;
  wide?: boolean;
};

// Карточка графика: заголовок, короткая подпись, график; нажатие на элемент открывает список справа. Те же элементы
// есть списком «Открыть список»: с клавиатуры и на телефоне, где точное нажатие на мелкий элемент неудобно.
export function ChartCard({ title, meta, spec, onDrill, legend, wide }: Props) {
  return (
    <section className={`${pageStyles.card} ${wide ? styles.wide : ""}`} aria-label={title}>
      <div className={pageStyles.cardHead}>
        <h3 className={pageStyles.cardTitle}>{title}</h3>
        {meta && <span className={pageStyles.cardMeta}>{meta}</span>}
      </div>
      {legend}
      {spec.empty ? (
        <p className={pageStyles.chartEmpty}>За период данных нет.</p>
      ) : (
        <>
          <EChart option={spec.option} height={spec.height} label={title} onClick={(click) => {
            const drill = spec.drill(click);
            if (drill) onDrill(drill);
          }} />
          <ElementPicker title={title} choices={spec.choices} onPick={onDrill} />
        </>
      )}
    </section>
  );
}

export function ElementPicker({ title, choices, onPick }: {
  title: string;
  choices: { label: string; drill: Drill }[];
  onPick: (drill: Drill) => void;
}) {
  if (!choices.length) return null;
  return (
    <label className={`${styles.picker} ${styles.pickerBottom}`}>
      <span>Открыть список</span>
      <select value="" aria-label={`Открыть список сигналов графика «${title}»`} onChange={(event) => {
        const choice = choices[Number(event.target.value)];
        if (choice) onPick(choice.drill);
      }}>
        <option value="">Выберите элемент</option>
        {choices.slice(0, 80).map((choice, index) => <option key={index} value={index}>{choice.label}</option>)}
      </select>
    </label>
  );
}

export function Legend({ items }: { items: { label: string; color: string; ring?: boolean }[] }) {
  return (
    <ul className={styles.legend} aria-label="Обозначения">
      {items.map((item) => (
        <li key={item.label}><i className={item.ring ? styles.legendRing : styles.legendDot} style={{ color: item.color }} />{item.label}</li>
      ))}
    </ul>
  );
}
