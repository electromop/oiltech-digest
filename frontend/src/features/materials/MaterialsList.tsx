import { Icon } from "../feedbackJournal/icons";
import { dayMonth } from "../feedbackJournal/wording";
import { originOf, whatOf, type Entry } from "./entries";
import { DocumentTrail, Trail } from "./MaterialTrail";

// Список слева. Первая строка говорит, что это и откуда: значок показывает вид, цвет и слова называют источник.

export function MaterialsList({ entries, authors, chosen, older, onPick }: {
  entries: Entry[];
  // Называть, кто прислал: в списке участника все материалы его.
  authors: boolean;
  chosen: string | null;
  // Сколько прежних материалов сервер не прислал: список держит последние 200.
  older: number;
  onPick: (key: string) => void;
}) {
  return (
    <ul className="mlList" aria-label="Материалы">
      {entries.map((entry) => {
        const [what, from] = [whatOf(entry), originOf(entry)];
        return (
          <li key={entry.key}>
            <button type="button" className="mlItem" data-key={entry.key} aria-current={chosen === entry.key ? "true" : undefined} onClick={() => onPick(entry.key)}>
              <span className={`mlTile mlFrom-${from.tone}`}><Icon name={what.icon} /></span>
              <span className="mlOrigins">
                <span className={`mlFrom-${from.tone}`}>{what.label} {from.phrase}</span>
                <small>{authors && entry.type === "material" ? `${entry.material.author}, ` : ""}{dayMonth(entry.at)}</small>
              </span>
              <b className="mlName">{entry.title}</b>
              {entry.type === "material" ? <Trail material={entry.material} /> : <DocumentTrail document={entry.document} />}
              <Icon name="right" />
            </button>
          </li>
        );
      })}
      {older > 0 ? <li className="mlOlder">Здесь последние материалы, более ранних ещё {older}</li> : null}
    </ul>
  );
}
