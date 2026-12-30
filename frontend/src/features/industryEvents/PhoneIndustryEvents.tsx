import { useState } from "react";
import { createDownload } from "../../api/cabinet";
import { EVENT_FILES } from "../../api/industryEvents";
import { downloadFile, haptic } from "../../telegram/webApp";
import { ErrorState, LoadingState } from "../shared/ScreenState";
import { AreaMap, MAP_HEAD } from "./AreaMap";
import type { Hands } from "./hands";
import { Icon } from "./icons";
import { useWidth } from "./measure";
import { isHome, PLACES } from "./model";
import { Months } from "./Months";
import { EmptyMine } from "./NearEvents";
import { Signup } from "./Signup";
import { useEventsData, type ScreenProps } from "./useEventsData";
import { TABS, useEventsView } from "./useEventsView";
import "./styles/index.css";

// «Конференции» в кабинете: те же данные и те же «Мои», карта на всю ширину, месяцы полосками, мероприятие анкетой. Ленты
// года на телефоне нет: на такой ширине названия не прочитать. Список правят на сайте.

const PHONE_WIDTH = 358;
const NEAREST = 4;

export function PhoneIndustryEvents({ onOpenCard, ...props }: ScreenProps & { onOpenCard: (signalId: number) => void }) {
  const data = useEventsData(props);
  if (data.failed) return <ErrorState what="конференции" offline={data.failed === "offline"} onRetry={data.reload} />;
  if (!data.list) return <LoadingState label="Загружаем конференции" onRetry={data.reload} />;
  return <Section data={data} showToast={props.showToast} onOpenCard={onOpenCard} />;
}

function Section({ data, showToast, onOpenCard }: { data: ReturnType<typeof useEventsData>; showToast: ScreenProps["showToast"];
  onOpenCard: (signalId: number) => void }) {
  const { events, today } = data.list!;
  const [box, width] = useWidth<HTMLDivElement>(PHONE_WIDTH);
  const [signup, setSignup] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const view = useEventsView(events);
  const { tab, scope, other, counts, area } = view;
  const mine = tab === "mine";
  const asked = events.find((e) => e.id === signup);
  const hands: Hands = {
    all: events, today, canEdit: false, phone: true, lit: view.lit, onLit: () => undefined, onOpen: view.reveal, onEdit: () => undefined,
    onSignup: (e) => setSignup(e.id), onUnmark: (e) => void data.mark(e, false), onCard: onOpenCard,
  };

  // Telegram скачивает файл сам, без входа: ссылка одноразовая.
  async function save(ref: string) {
    setBusy(true);
    try {
      const link = await createDownload(EVENT_FILES, ref);
      if (await downloadFile(link.url, link.file_name)) haptic.success();
    } catch (error) {
      haptic.error();
      showToast(error instanceof Error && error.message ? error.message : "Не удалось скачать файл", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div ref={box} className="cvScreen cvPhone">
      <div className="cvTabs" role="tablist" aria-label="Что показать">
        {TABS.map(([key, title]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => { haptic.selection(); view.turn(key); }}>
            {title} <b>{counts[key]}</b></button>
        ))}
      </div>
      {mine && !counts.mine ? (
        <EmptyMine events={events} columns={1} rows={{ home: NEAREST, away: 0 }} hands={hands} onAll={() => view.turn("next")} />
      ) : (
        <>
          {mine ? null : (
            <AreaMap key={scope} scope={scope} list={view.here} height={Math.round((width - 2) / (scope === "ru" ? 1.863 : 2.22)) + MAP_HEAD + 16} picked={area}
              onPick={(name) => view.pick(name)} lit={view.lit} onLit={() => undefined} touch home={view.side.filter(isHome).length} onHome={() => view.swap("ru")}
              extra={area ? null : (
                <button type="button" className="cvOpen" onClick={() => view.swap(other)}>{PLACES[other]} {view.there.length}<Icon name="right" size={16} /></button>
              )} />
          )}
          {view.shown.length ? (
            <Months title={mine ? "Мои конференции" : "По месяцам"} list={view.shown} mine={mine} opened={view.open} onToggle={view.toggle} onAll={view.setOpen} hands={hands}
              exports={mine ? (
                <>
                  {view.side.some((e) => e.starts_on) ? (
                    <button type="button" className="ghostButton compactButton" disabled={busy} onClick={() => void save("my.ics")}>
                      <Icon name="calendar" size={16} />В календарь</button>
                  ) : null}
                  <button type="button" className="ghostButton compactButton" disabled={busy} onClick={() => void save("my.xlsx")}>
                    <Icon name="table" size={16} />В таблицу</button>
                </>
              ) : null} />
          ) : <div className="emptyState">{tab === "past" ? "Прошедших мероприятий пока нет." : "Предстоящих мероприятий пока нет."}</div>}
        </>
      )}
      {asked ? (
        <Signup e={asked} today={today} telegram onMark={(on) => data.mark(asked, on)} onClose={() => setSignup(null)}
          calendar={(look) => <button type="button" {...look} disabled={busy} onClick={() => void save(`${asked.id}.ics`)} />} />
      ) : null}
    </div>
  );
}
