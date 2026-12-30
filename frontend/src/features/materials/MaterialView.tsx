import type { Material } from "../../api/cabinet";
import { documentOriginalUrl } from "../../api/documents";
import { colleagueMaterialFileUrl } from "../../api/materials";
import { statusLabel } from "../documents/documentUtils";
import { Icon } from "../feedbackJournal/icons";
import { dayMonth } from "../feedbackJournal/wording";
import { verdictName } from "../signals/SignalFeedbackForm";
import { useSectionsUnder } from "./balance";
import { DocumentView } from "./DocumentView";
import { originOf, whatOf, type Entry } from "./entries";
import { documentState, Steps } from "./MaterialTrail";
import { Passport, type Mark } from "./Passport";

// Материал целиком: что это и откуда, кнопки, текст; рядом, что с ним сейчас.

export type EntryActions = {
  isAdmin: boolean;
  onEdit: (material: Material) => void;
  onRemove: (entry: Entry) => void;
  // В кабинете карточка открывается на вкладке «Лента», а не ссылкой; «Отклонённых» там нет.
  onOpenCard?: (signalId: number) => void;
  // В Telegram файл скачивает система по одноразовой ссылке, а не браузер.
  onDownload?: (entry: Entry) => void;
  onUnauthorized: () => void;
};

function marksOf(entry: Entry, isAdmin: boolean): Mark[] {
  const [what, from] = [whatOf(entry), originOf(entry)];
  const day = entry.at ? dayMonth(entry.at) : "";
  return [
    { label: "Что", value: what.label, note: what.detail, icon: what.icon },
    { label: "Откуда", value: from.label, note: from.detail, icon: from.icon, tone: from.tone },
    ...(entry.type === "material" ? [
      isAdmin ? { label: "Кто прислал", value: entry.material.author, note: day } : { label: "Когда", value: day },
      { label: isAdmin ? "Оценка автора" : "Ваша оценка", value: verdictName(entry.material.verdict) },
    ] : [
      { label: "Когда", value: day, note: statusLabel(String(entry.document.status)).toLowerCase() },
      { label: "Нашли", value: documentState(entry.document).text },
    ]),
  ];
}

// Куда ведёт карточка: бизнес в бизнес-ленту, остальное на радар; убранное и «Другое» лежит в «Отклонённых», а они
// открыты только администратору.
function cardOf({ signal_id, progress }: Material, isAdmin: boolean): { href: string; text: string; hidden: boolean } | null {
  if (!signal_id || progress.station === "otbor" && progress.state === "waiting") return null;
  const hidden = progress.state === "stopped" || progress.category === "other";
  if (hidden && !isAdmin) return null;
  const screen = progress.category === "business" ? "business-feed" : "signal-radar";
  return { hidden, text: hidden ? "Найти в «Отклонённых»" : "Открыть карточку в ленте",
    href: `?screen=${screen}&q=${encodeURIComponent(`#${signal_id}`)}${hidden ? "&hidden=1" : ""}` };
}

// Откуда материал взят: страница или файл.
function sourceOf(entry: Entry, onDownload: EntryActions["onDownload"]) {
  if (entry.type === "material" && entry.material.url) {
    return <a className="ghostButton" href={entry.material.url} target="_blank" rel="noreferrer noopener"><Icon name="out" size={18} />Открыть ссылку</a>;
  }
  const file = entry.type === "document" ? documentOriginalUrl(entry.document.id) : entry.material.has_file ? colleagueMaterialFileUrl(entry.material.id) : null;
  if (!file) return null;
  const text = <><Icon name="download" size={18} />Скачать файл</>;
  return onDownload ? <button type="button" className="ghostButton" onClick={() => onDownload(entry)}>{text}</button>
    : <a className="ghostButton" href={file} download>{text}</a>;
}

function Buttons({ entry, actions }: { entry: Entry; actions: EntryActions }) {
  const { isAdmin, onEdit, onRemove, onOpenCard, onDownload } = actions;
  const material = entry.type === "material" ? entry.material : null;
  const source = sourceOf(entry, onDownload);
  const found = material ? cardOf(material, isAdmin) : null;
  const card = found?.hidden && onOpenCard ? null : found;
  if (!source && !card && !isAdmin) return null;
  return (
    <div className="mlActs">
      {source}
      {material && card ? (onOpenCard
        ? <button type="button" className="ghostButton" onClick={() => onOpenCard(material.signal_id!)}>{card.text}</button>
        : <a className="ghostButton" href={card.href}>{card.text}</a>) : null}
      {isAdmin && material ? <button type="button" className="ghostButton mlEnd" onClick={() => onEdit(material)}>Править</button> : null}
      {isAdmin ? <button type="button" className={material ? "dangerButton" : "dangerButton mlEnd"} onClick={() => onRemove(entry)}>Удалить</button> : null}
    </div>
  );
}

export function MaterialView({ entry, actions }: { entry: Entry; actions: EntryActions }) {
  return (
    <div className="mlFrame"><article className="mlView">
      <h2>{entry.title}</h2>
      <Passport cells={marksOf(entry, actions.isAdmin)} />
      <Buttons entry={entry} actions={actions} />
      {entry.type === "material" ? <MaterialText key={contentKey(entry.material)} material={entry.material} />
        : <DocumentView key={`${entry.document.id}:${entry.document.status}`} id={entry.document.id} onUnauthorized={actions.onUnauthorized} />}
    </article></div>
  );
}

// Изменилось то, что занимает место (правка, ответ «Отбора»): столбцы раскладываются заново.
const contentKey = ({ id, description, verdict, verdict_comment, companies, progress }: Material) =>
  JSON.stringify([id, description, verdict, verdict_comment, companies, progress.label, progress.why]);

function MaterialText({ material }: { material: Material }) {
  const { progress, verdict, verdict_comment, companies } = material;
  const [box, under] = useSectionsUnder();
  const known = ([
    // Причину отказа называет сам путь; здесь объяснение решения «брать».
    ["Почему «Отбор» взял", progress.state === "stopped" ? null : progress.why],
    [`Почему «${verdictName(verdict)}»`, verdict_comment],
    ["Компании", companies.join(", ")],
  ] as Array<[string, string | null]>).filter((one): one is [string, string] => Boolean(one[1]));
  // Самому длинному в общей полосе достаются два столбца, остальные встают друг под другом в одном.
  const longest = Math.max(...known.map(([, text]) => text.length));
  const wide = known.length > 1 ? known.findIndex(([, text]) => text.length === longest) : -1;
  const loose = known.map(([name, text], index) => (
    <section key={name} className={index === wide ? "mlWide" : undefined}><h3>{name}</h3><p>{text}</p></section>
  ));
  return (
    <div className={loose.length ? "mlRead" : "mlRead mlRead-plain"} ref={box}>
      <div className="mlMain">
        <p className="mlText">{material.description}</p>
        {loose.filter((_, index) => under.includes(index))}
      </div>
      <aside className="mlSide" aria-label="Что известно о материале">
        <div className="mlCells">
          <section><h3>Что с ним сейчас</h3><Steps material={material} /></section>
          {loose.filter((_, index) => !under.includes(index))}
        </div>
      </aside>
    </div>
  );
}
