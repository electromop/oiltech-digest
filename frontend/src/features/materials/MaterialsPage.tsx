import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { createDownload, getMaterials, type Material, type MaterialsList as MaterialsAnswer } from "../../api/cabinet";
import { deleteDocument, listDocuments } from "../../api/documents";
import { deleteColleagueMaterial } from "../../api/materials";
import type { UploadedDocument } from "../../api/types";
import { materialFromAddress } from "../../app/address";
import { useBackButton } from "../../telegram/buttons";
import { confirmAction, downloadFile, haptic, inTelegram } from "../../telegram/webApp";
import { detailText, isDocumentPending } from "../documents/documentUtils";
import { Icon } from "../feedbackJournal/icons";
import { Stale } from "../feedbackJournal/Stale";
import { Dialog } from "../shared/Dialog";
import { ErrorState, failureOf, LoadingState, type LoadFailure } from "../shared/ScreenState";
import { useNarrowScreen } from "../signals/useNarrowScreen";
import { entriesOf, type Entry } from "./entries";
import { MaterialForm, type Draft } from "./MaterialForm";
import { MaterialsList } from "./MaterialsList";
import { MaterialView, type EntryActions } from "./MaterialView";
import { ReportForm } from "./ReportForm";
import { waitsForPlatform } from "./stations";
// Значки, тона и переключатель общие с «Обратной связью».
import "../feedbackJournal/styles/feedback.css";
import "./styles/materials.css";
import "./styles/reading.css";
import "./styles/form.css";

// «Материалы»: один раздел для сайта и Telegram. Участник видит только присланное им, администратор всё и документы. Главное на экране сам материал: что это, откуда пришло, кто прислал и о
// чём он. Путь через «Отбор» и балл до выпуска стоит рядом мелкой подсказкой.

type Props = {
  isAdmin: boolean;
  onUnauthorized: () => void;
  showToast: (text: string, tone?: "default" | "error") => void;
  onOpenCard?: (signalId: number) => void;
};

type Filter = "all" | "mine" | "documents";
const FILTERS: Array<{ value: Filter; name: string; fits: (entry: Entry) => boolean }> = [
  { value: "all", name: "Все", fits: () => true },
  { value: "mine", name: "Мои", fits: (entry) => entry.type === "material" && entry.material.mine },
  { value: "documents", name: "Документы", fits: (entry) => entry.type === "document" },
];
// Открытое окно: новый материал, отчёт на разбор или правка присланного.
type Sheet = "send" | "report" | Material | null;
const REPORT = "Разобрать отчёт на факты";
const SEND = "Прислать материал";
const REFRESH_MS = 15000;
const DOCUMENTS_MS = 5000;
// Окно подтверждения Telegram берёт до 256 знаков.
const short = (title: string) => (title.length > 80 ? `${title.slice(0, 79).trimEnd()}…` : title);

export function MaterialsPage({ isAdmin, onUnauthorized, showToast, onOpenCard }: Props) {
  const narrow = useNarrowScreen();
  const [data, setData] = useState<MaterialsAnswer | null>(null);
  const [documents, setDocuments] = useState<UploadedDocument[]>([]);
  const [failed, setFailed] = useState<LoadFailure>(null);
  const [filter, setFilter] = useState<Filter>("all");
  // Материал из адреса (?material=12) открыт сразу.
  const [picked, setPicked] = useState<string | null>(() => {
    const asked = materialFromAddress();
    return asked ? `m${asked}` : null;
  });
  const [sheet, setSheet] = useState<Sheet>(null);
  const draft = useRef<Draft | null>(null);
  const sending = useRef(false);
  // Поздний ответ на прежний запрос список не перезаписывает: иначе опрос прятал бы только что присланное.
  const request = useRef(0);
  // Материал, открытый на компьютере сам: новый сверху его не сменит, пока человек читает.
  const held = useRef<string | null>(null);
  const screen = useRef<HTMLElement>(null);
  const outer = useRef({ onUnauthorized });
  outer.current = { onUnauthorized };

  const load = useCallback(async () => {
    const number = ++request.current;
    try {
      const [found, uploaded] = await Promise.all([getMaterials(isAdmin), isAdmin ? listDocuments() : null]);
      if (number !== request.current) return;
      setData(found);
      setDocuments(Array.isArray(uploaded?.documents) ? uploaded.documents : []);
      setFailed(null);
    } catch (error) {
      if (number !== request.current) return;
      if (error instanceof ApiError && error.status === 401) outer.current.onUnauthorized();
      else setFailed(failureOf(error));
    }
  }, [isAdmin]);

  useEffect(() => { void load(); }, [load]);
  // Пока материал ждёт платформу или документ разбирается, список обновляется сам.
  const every = documents.some(isDocumentPending) ? DOCUMENTS_MS : data?.materials.some(waitsForPlatform) ? REFRESH_MS : 0;
  useEffect(() => {
    if (!every) return;
    const timer = window.setInterval(() => { if (!document.hidden) void load(); }, every);
    return () => window.clearInterval(timer);
  }, [every, load]);

  const entries = useMemo(() => entriesOf(data?.materials ?? [], documents), [data, documents]);
  const shown = entries.filter(FILTERS.find((one) => one.value === filter)!.fits);
  // На компьютере справа всегда что-то открыто, на телефоне сначала список, а материал своим экраном.
  const chosen = entries.find((entry) => entry.key === picked) ?? (narrow ? undefined : shown.find((entry) => entry.key === held.current) ?? shown[0]);
  held.current = chosen?.key ?? null;
  const reading = narrow ? chosen?.key ?? null : null;
  const close = () => setPicked(null);
  const closeSheet = () => { if (!sending.current) setSheet(null); };
  const onBusy = (busy: boolean) => { sending.current = busy; };
  useBackButton(sheet ? closeSheet : reading ? close : null);

  // Телефон: материал открывается с начала, а возврат ведёт к той же строке списка. Открытый по адресу строки не помнит
  // (top пуст): страница сама встаёт к ней.
  const left = useRef<{ key: string; top: number | null } | null>(null);
  useLayoutEffect(() => {
    if (reading) {
      window.scrollTo({ top: 0 });
      screen.current?.querySelector<HTMLElement>(".mlBack")?.focus({ preventScroll: true });
      left.current ??= { key: reading, top: null };
    } else if (left.current) {
      const { key, top } = left.current;
      if (top !== null) window.scrollTo({ top });
      screen.current?.querySelector<HTMLElement>(`[data-key="${key}"]`)?.focus({ preventScroll: top !== null });
      left.current = null;
    }
  }, [reading]);

  function pick(key: string) {
    haptic.selection();
    if (narrow) left.current = { key, top: window.scrollY };
    setPicked(key);
    // Компьютер: длинный прежний материал мог увести страницу вниз, чтение начинается с начала.
    const inbox = narrow ? null : screen.current?.querySelector(".mlInbox");
    if (inbox && inbox.getBoundingClientRect().top < 0) inbox.scrollIntoView({ block: "start" });
  }

  async function remove(entry: Entry) {
    const material = entry.type === "material";
    const text = entry.type === "material"
      ? `Материал «${short(entry.title)}» удалится безвозвратно${entry.material.has_file ? " вместе с файлом" : ""}, а его карточка уйдёт из лент.`
      : `Документ «${short(entry.title)}» и его разбор удалятся безвозвратно.`;
    if (!(await confirmAction(text, { title: material ? "Удалить материал?" : "Удалить документ?", confirm: "Удалить" }))) return;
    try {
      await (entry.type === "material" ? deleteColleagueMaterial(entry.material.id) : deleteDocument(entry.document.id));
      showToast(material ? "Материал удалён" : "Документ удалён");
      close();
      await load();
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
      else showToast(detailText(error, "Не удалось удалить. Проверьте связь и попробуйте ещё раз"), "error");
    }
  }

  async function download(entry: Entry) {
    try {
      const link = await (entry.type === "material" ? createDownload("material_file", String(entry.material.id)) : createDownload("document_file", String(entry.document.id)));
      // Отказ в окне Telegram: ничего не скачано, отклика успеха нет.
      if (await downloadFile(link.url, link.file_name)) haptic.success();
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
      else showToast(detailText(error, "Не удалось скачать файл. Проверьте связь и попробуйте ещё раз"), "error");
    }
  }

  function done(key: string | null, text: string) {
    setSheet(null);
    if (key) {
      setFilter("all");
      setPicked(key);
      if (narrow) left.current = { key, top: 0 };
    }
    showToast(text);
    void load();
  }

  const actions: EntryActions = { isAdmin, onOpenCard, onUnauthorized, onEdit: setSheet, onRemove: (entry) => void remove(entry),
    onDownload: inTelegram() ? (entry) => void download(entry) : undefined };
  const send = <button key="send" type="button" className="primaryButton" onClick={() => setSheet("send")}><Icon name="plus" size={18} />{SEND}</button>;
  const report = isAdmin ? <button key="report" type="button" className="ghostButton" onClick={() => setSheet("report")}>{REPORT}</button> : null;
  const about = isAdmin ? "Ссылки, файлы и события от коллег, присланные здесь или боту в Telegram."
    : "Ваши ссылки, файлы и события, присланные здесь или боту в Telegram. Этот список видите вы и администраторы.";
  // Участнику выбирать не из чего: здесь только своё.
  const choice = isAdmin ? (
    <div key="filter" className="fdSwitch mlFilter" role="group" aria-label="Какие материалы показать">
      {FILTERS.map(({ value, name, fits }) => (
        <button key={value} type="button" aria-pressed={filter === value} onClick={() => { haptic.selection(); setFilter(value); setPicked(null); }}>
          {name} <b>{entries.filter(fits).length}</b>
        </button>
      ))}
    </div>
  ) : null;

  return (
    <section className="screenStack mlScreen" ref={screen}>
      {reading && chosen ? (
        <>
          <button type="button" className="mlBack" onClick={close}><Icon name="left" />{isAdmin ? "Все материалы" : "Мои материалы"}</button>
          <section className="panel" aria-label="Выбранный материал"><MaterialView entry={chosen} actions={actions} /></section>
        </>
      ) : (
        <>
          <header className="screenHeader">
            <div>
              <h1>Материалы</h1>
              <p>{about} «Отбор» читает каждый материал и решает, станет ли он сигналом.</p>
            </div>
            {data && !isAdmin && !narrow ? send : null}
          </header>
          {failed && !data ? <ErrorState what="материалы" offline={failed === "offline"} onRetry={() => void load()} /> : null}
          {failed && data ? <Stale what="материалы" onRetry={() => void load()} /> : null}
          {!data && !failed ? <LoadingState label="Загружаем материалы" onRetry={() => void load()} /> : null}
          {/* На телефоне сюда заходят прислать: кнопка первая. */}
          {data && (isAdmin || narrow) ? <div className="mlTools">{narrow ? [send, choice, report] : [choice, <div key="buttons" className="mlSend">{report}{send}</div>]}</div> : null}
          {data && !shown.length ? (
            <div className="panel mlEmpty">
              <p>{filter === "documents" ? "Документов пока нет. Загрузите отчёт, и платформа соберёт из него факты." : isAdmin && filter === "all" ? "Материалов пока нет. Пришлите первый." : "Вы пока ничего не присылали."}</p>
            </div>
          ) : null}
          {shown.length ? (
            <div className="mlInbox">
              <MaterialsList entries={shown} authors={isAdmin} chosen={chosen?.key ?? null} older={filter === "all" && data ? data.total - data.materials.length : 0} onPick={pick} />
              {chosen ? <section className="panel" aria-label="Выбранный материал"><MaterialView entry={chosen} actions={actions} /></section> : null}
            </div>
          ) : null}
        </>
      )}

      <Dialog open={sheet !== null} title={sheet === "send" ? SEND : sheet === "report" ? REPORT : "Править материал"} onClose={closeSheet}>
        {sheet === "report" ? (
          <ReportForm onUnauthorized={onUnauthorized} onCancel={closeSheet} onBusy={onBusy}
            onDone={(id, again) => done(id ? `d${id}` : null, again ? "Такой файл уже был загружен" : "Файл принят, идёт разбор")} />
        ) : sheet === "send" ? (
          <MaterialForm draft={draft} verdicts={data?.verdicts ?? []} onUnauthorized={onUnauthorized} onCancel={closeSheet} onBusy={onBusy}
            onDone={(id) => done(`m${id}`, "Материал отправлен. «Отбор» прочитает его за несколько часов")} />
        ) : sheet ? (
          <MaterialForm material={sheet} verdicts={data?.verdicts ?? []} onUnauthorized={onUnauthorized} onCancel={closeSheet} onBusy={onBusy}
            onDone={() => done(null, "Материал сохранён")} />
        ) : null}
      </Dialog>
    </section>
  );
}
