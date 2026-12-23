import type { Article, DigestContentItem, DigestMaterial, IssueMaterialPatch } from "../../api/types";
import { scoreClass } from "../shared/scoreScale";
import { DigestMaterialEditor, HypothesisLine, MissingLine, ReadinessLine } from "./DigestMaterialEditor";

export type ItemKind = { kind: string | null; label: string | null };
// Материал, как он выглядит в самом выпуске: вид и суть, сжатая сервером под площадь карточки выпуска.
export type IssueItem = ItemKind & { summary: string | null };
// Ключ материала выпуска: «article:12» или «signal:34» (поля материала PDF, #162).
export const materialKey = (kind: "article" | "signal", id: number | null | undefined) => `${kind}:${id}`;

type Props = {
  items: Article[];
  // Сигналы радара, отмеченные в дайджест: в черновике не хранятся, в выпуске идут после статей, по баллу.
  radarItems: DigestContentItem[];
  available: Article[];
  issueItems: Map<number, IssueItem>;
  readOnly: boolean;
  busy: boolean;
  hasManualChanges: boolean;
  draftInfo: string;
  onMove: (articleId: number, direction: -1 | 1) => void;
  onRemoveFromIssue: (articleId: number) => void;
  onRemoveFromDigest: (articleId: number) => void;
  onRemoveSignal: (signalId: number) => void;
  onAdd: (articleId: number) => void;
  // Поля материалов PDF по ключу (#162): правленый заголовок, чего не хватает, правка материала.
  materials: Map<string, DigestMaterial>;
  // Править материал может только администратор (#188).
  canEdit: boolean;
  // Раздел «Гипотеза для Компании» включён (сессия, hypothesis_enabled; выключен решением владельца 22.11).
  hypothesisEnabled: boolean;
  editing: string | null;
  onEdit: (key: string | null) => void;
  onSaveMaterial: (material: DigestMaterial, patch: IssueMaterialPatch) => void;
};

type FilterProps = {
  search: string;
  tag: string;
  topTags: string[];
  scoreMin: number;
  scoreMax: number;
  onSearch: (value: string) => void;
  onTag: (value: string) => void;
  onScoreMin: (value: number) => void;
  onScoreMax: (value: number) => void;
};

// Фильтры состава: поиск, тема и балл; на узкой колонке: по два в ряд, на телефоне: столбиком.
export function DigestFilters(props: FilterProps) {
  return (
    <div className="digestFiltersRow">
      <label className="field">
        <span>Поиск</span>
        <input value={props.search} onChange={(event) => props.onSearch(event.target.value)} placeholder="Найти статью" />
      </label>
      <label className="field">
        <span>Тема</span>
        <select value={props.tag} onChange={(event) => props.onTag(event.target.value)}>
          <option value="">Все темы</option>
          {props.topTags.map((option) => (
            <option key={option} value={option}>{option}</option>
          ))}
        </select>
      </label>
      <label className="field digestScoreField">
        <span>Балл от</span>
        <input type="number" inputMode="numeric" value={props.scoreMin} onChange={(event) => props.onScoreMin(Number(event.target.value || 0))} />
      </label>
      <label className="field digestScoreField">
        <span>Балл до</span>
        <input type="number" inputMode="numeric" value={props.scoreMax} onChange={(event) => props.onScoreMax(Number(event.target.value || 100))} />
      </label>
    </div>
  );
}

function formatDate(value: string | null) {
  return value ? new Date(`${value}T00:00:00`).toLocaleDateString("ru-RU") : "без даты";
}

// Балла ещё нет (приняла «Отбор», «Карточка» не оценила): «без баллов», как на витринах (#132), а не «0».
function ScoreMark({ score, title }: { score?: number | null; title: string }) {
  const value = Number(score || 0);
  if (value <= 0) return <span className="miniPill muted" title="Баллов пока нет">без баллов</span>;
  return (
    <span className={`scoreBadge ${scoreClass(value)}`} title={title}>
      <strong>{Math.round(value)}</strong>
    </span>
  );
}

// Плашка «Технология / Бизнес» у материала выпуска (решение владельца 23.10): та же, что в самом выпуске.
export function KindBadge({ kind }: { kind?: ItemKind }) {
  if (!kind?.kind || !kind.label) return null;
  return <span className={`kindBadge ${kind.kind}`}>{kind.label}</span>;
}

// Состав выпуска одним списком в порядке письма и DOCX (решение владельца 24.10): статьи очереди, за ними сигналы
// радара; откуда материал, говорит плашка «Технология / Бизнес». Порядок PDF считается сам: раздел, рубрика, балл
// (#161). Статьи двигаются стрелками, «Из выпуска» убирает только из этого выпуска, «Из дайджеста» снимает отметку;
// ниже: отмеченное, но не вошедшее в выпуск. Суть здесь, как в письме, короткая; в PDF она целиком.
export function DigestQueue(props: Props) {
  const { items, radarItems, available, issueItems, readOnly, busy, materials, editing, hypothesisEnabled } = props;

  // «Править» у материала, чьи поля можно менять: месяц открыт, у материала есть сигнал (ADR 0006), правит
  // администратор (#188).
  function editButton(key: string) {
    const material = materials.get(key);
    if (readOnly || !props.canEdit || !material?.material_signal_id) return null;
    return (
      <button type="button" className="ghostButton compactButton" aria-expanded={editing === key}
        onClick={() => props.onEdit(editing === key ? null : key)}>
        Править
      </button>
    );
  }

  function editor(key: string) {
    const material = materials.get(key);
    if (editing !== key || !material) return null;
    return (
      <DigestMaterialEditor material={material} busy={busy} onCancel={() => props.onEdit(null)}
        onSave={(patch) => props.onSaveMaterial(material, patch)} hypothesisEnabled={hypothesisEnabled} />
    );
  }
  return (
    <div className="digestQueuePanel">
      <div className="digestQueueHeader">
        <div>
          <strong>Очередь выпуска</strong>
          <div className="metaText">{props.draftInfo}</div>
        </div>
        <div className="digestQueueHeaderMeta">
          {props.hasManualChanges ? <span className="miniPill warn">есть несохранённые изменения</span> : null}
          <span className="badge">{items.length + radarItems.length}</span>
        </div>
      </div>
      <ol className="digestPickListReact">
        {items.map((article, index) => (
          <li className="digestPickRow revealIn" key={article.id}>
            <div className="digestPickTop">
              <div className="digestPickIndex" aria-hidden="true">{String(index + 1).padStart(2, "0")}</div>
              <div className="digestPickMain">
                <div className="digestPickMetaRow">
                  <KindBadge kind={issueItems.get(article.id)} />
                  <span className="metaText">{article.tag}</span>
                </div>
                <a href={article.url} target="_blank" rel="noreferrer">
                  <strong>{materials.get(materialKey("article", article.id))?.title || article.title}</strong>
                </a>
              </div>
              <ScoreMark score={article.score} title="Балл материала" />
            </div>
            <p className="digestPickSummary">{issueItems.get(article.id)?.summary || article.summary || "Суть ещё не сформирована."}</p>
            <HypothesisLine material={materials.get(materialKey("article", article.id))}
              hypothesisEnabled={hypothesisEnabled} />
            <ReadinessLine material={materials.get(materialKey("article", article.id))} />
            <MissingLine material={materials.get(materialKey("article", article.id))}
              hypothesisEnabled={hypothesisEnabled} />
            <div className="digestPickFooter">
              <span>{article.source}</span>
              <span>{formatDate(article.date)}</span>
              {readOnly ? null : (
                <span className="digestPickActions">
                  {editButton(materialKey("article", article.id))}
                  <button
                    type="button"
                    className="ghostButton compactButton"
                    disabled={index === 0}
                    onClick={() => props.onMove(article.id, -1)}
                    aria-label="Поднять материал выше"
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    className="ghostButton compactButton"
                    disabled={index === items.length - 1}
                    onClick={() => props.onMove(article.id, 1)}
                    aria-label="Опустить материал ниже"
                  >
                    ↓
                  </button>
                  <button type="button" className="ghostButton compactButton" onClick={() => props.onRemoveFromIssue(article.id)}>
                    Из выпуска
                  </button>
                  <button type="button" className="dangerButton compactButton" disabled={busy} onClick={() => props.onRemoveFromDigest(article.id)}>
                    Из дайджеста
                  </button>
                </span>
              )}
            </div>
            {editor(materialKey("article", article.id))}
          </li>
        ))}
        {radarItems.map((item, index) => (
          <li className="digestPickRow revealIn" key={`signal-${item.signal_id ?? item.url}`}>
            <div className="digestPickTop">
              <div className="digestPickIndex" aria-hidden="true">{String(items.length + index + 1).padStart(2, "0")}</div>
              <div className="digestPickMain">
                <div className="digestPickMetaRow">
                  <KindBadge kind={{ kind: item.kind ?? null, label: item.kind_label ?? null }} />
                  <span className="metaText">{item.category}</span>
                </div>
                <a href={item.url} target="_blank" rel="noreferrer">
                  <strong>{item.title}</strong>
                </a>
              </div>
              <ScoreMark score={item.score} title="Балл сигнала" />
            </div>
            <p className="digestPickSummary">{item.summary || "Суть ещё не сформирована."}</p>
            <HypothesisLine material={materials.get(materialKey("signal", item.signal_id))}
              hypothesisEnabled={hypothesisEnabled} />
            <ReadinessLine material={materials.get(materialKey("signal", item.signal_id))} />
            <MissingLine material={materials.get(materialKey("signal", item.signal_id))}
              hypothesisEnabled={hypothesisEnabled} />
            <div className="digestPickFooter">
              {item.source ? <span>{item.source}</span> : null}
              {item.published_at ? <span>{formatDate(item.published_at)}</span> : null}
              {readOnly || item.signal_id == null ? null : (
                <span className="digestPickActions">
                  {editButton(materialKey("signal", item.signal_id))}
                  <button type="button" className="dangerButton compactButton" disabled={busy} onClick={() => props.onRemoveSignal(Number(item.signal_id))}>
                    Из дайджеста
                  </button>
                </span>
              )}
            </div>
            {editor(materialKey("signal", item.signal_id))}
          </li>
        ))}
      </ol>
      {available.length && !readOnly ? (
        <details className="digestAvailablePanel">
          <summary>
            Отмечено, но не в выпуске <span className="badge">{available.length}</span>
          </summary>
          <div className="digestAvailableList">
            {available.slice(0, 12).map((article) => (
              <div className="digestAvailableRow" key={article.id}>
                <div>
                  <strong>{article.title}</strong>
                  <div className="metaText">
                    <KindBadge kind={issueItems.get(article.id)} /> {article.tag} · {article.source}
                  </div>
                </div>
                <button type="button" className="ghostButton compactButton" onClick={() => props.onAdd(article.id)}>
                  Добавить
                </button>
              </div>
            ))}
          </div>
        </details>
      ) : null}
    </div>
  );
}
