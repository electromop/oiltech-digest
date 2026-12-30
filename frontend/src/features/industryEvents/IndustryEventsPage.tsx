import { useState } from "react";
import { eventFileUrl, type IndustryEvent } from "../../api/industryEvents";
import { askConfirm } from "../shared/confirm";
import { ErrorState, LoadingState } from "../shared/ScreenState";
import { AreaMap, MAP_HEAD } from "./AreaMap";
import { EventForm } from "./EventForm";
import type { Hands } from "./hands";
import { Icon } from "./icons";
import { emptyRows, topLayout } from "./layout";
import { scrollToElement, useWidth } from "./measure";
import { countEvents, isHome, PLACES } from "./model";
import { monthId, Months } from "./Months";
import { EmptyMine, NearEvents } from "./NearEvents";
import { Ribbon } from "./Ribbon";
import { Signup } from "./Signup";
import { Tabs } from "./Tabs";
import { useEventsData, type ScreenProps } from "./useEventsData";
import { MAP_ID, TABS, useEventsView } from "./useEventsView";
import "./styles/index.css";

// Раздел «Конференции» на компьютере: карта России, рядом карта мира и ближайшие мероприятия, лента года, месяцы полосками.
// У прошедших принятые сигналы, у предстоящих запись. «Мои» у каждого свои.

const LARGE_TEXT_FROM = 1504;

export function IndustryEventsPage({ email, ...props }: ScreenProps & { email: string }) {
  const data = useEventsData(props);
  if (data.failed) return <section className="screenStack"><ErrorState what="конференции" offline={data.failed === "offline"} onRetry={data.reload} /></section>;
  if (!data.list) return <section className="screenStack"><LoadingState label="Загружаем конференции" onRetry={data.reload} /></section>;
  return <Section data={data} email={email} />;
}

function Section({ data, email }: { data: ReturnType<typeof useEventsData>; email: string }) {
  const { events, themes, countries, today, can_edit: canEdit } = data.list!;
  const [box, width] = useWidth<HTMLDivElement>();
  const [form, setForm] = useState<{ e: IndustryEvent | null } | null>(null);
  const [signup, setSignup] = useState<number | null>(null);
  const view = useEventsView(events);
  const { tab, scope, other, area, side, here, there, shown, open, lit, setLit, counts } = view;
  const asked = events.find((e) => e.id === signup);
  const top = topLayout(width, window.innerHeight, scope);
  const large = width >= LARGE_TEXT_FROM;
  const mine = tab === "mine";
  const home = side.filter(isHome).length;
  const hands: Hands = {
    all: events, today, canEdit, phone: false, lit, onLit: setLit, onOpen: view.reveal, onEdit: (e) => setForm({ e }), onSignup: (e) => setSignup(e.id),
    onUnmark: (e) => void data.unmark(e), signals: data.signals, onCard: null,
  };

  async function remove(e: IndustryEvent) {
    const sure = await askConfirm(`«${e.name}» пропадёт из раздела и из «Моих» у всех, кто его отметил. Сигналы и публикации останутся в лентах.`,
      { title: "Удалить мероприятие?", confirm: "Удалить" });
    if (sure && await data.remove(e)) setForm(null);
  }
  // «Все мероприятия» у «Ближайших»: полный список карты, выбранная область его не сужает.
  function showAll() {
    if (area) view.pick(null);
    scrollToElement("cv-months", "start");
  }
  function toggleMonth(key: string) {
    view.toggle(key);
    if (!open.includes(key)) scrollToElement(monthId(key), "nearest");
  }

  return (
    <section className="screenStack cvScreen">
      <header className="cvHead">
        <h1>Конференции</h1>
        <Tabs label="Что показать" className="cvSwitch" items={TABS.map(([key, title]) => ({ key, title, count: counts[key] }))} open={tab} onOpen={view.turn} />
        <div className="cvFilters">
          {mine && !counts.mine ? null : (
            <>
              <div className="field">
                <select aria-label="Тема" value={view.theme} onChange={(event) => view.setTheme(event.target.value)}>
                  <option value="">Все темы</option>{themes.filter((name) => view.themes.has(name)).map((name) => <option key={name}>{name}</option>)}
                </select>
              </div>
              <div className="field">
                <select aria-label={scope === "ru" ? "Регион" : "Страна"} value={area ?? ""} onChange={(event) => view.pick(event.target.value || null)}>
                  <option value="">{scope === "ru" ? "Все регионы" : "Все страны"}</option>{view.areas.map((name) => <option key={name}>{name}</option>)}
                </select>
              </div>
            </>
          )}
          {canEdit ? <button type="button" className="primaryButton" onClick={() => setForm({ e: null })}><Icon name="plus" />Добавить</button> : null}
        </div>
      </header>
      <div ref={box} className="cvBoard">
        {mine && !counts.mine ? (
          <EmptyMine events={events} columns={top.roomy ? 5 : 4} rows={emptyRows(window.innerHeight)} hands={hands} onAll={() => view.turn("next")} />
        ) : (
          <>
            <div className="cvMaps" style={{ gridTemplateColumns: `minmax(0, 1fr) ${top.side}px` }}>
              <AreaMap key={scope} id={MAP_ID} scope={scope} list={here} height={top.map} picked={area} onPick={(name) => view.pick(name)} lit={lit} onLit={setLit}
                large={large} home={home} onHome={() => view.swap("ru")} />
              <div className="cvSide">
                {top.roomy ? (
                  <AreaMap key={other} scope={other} list={there} height={top.small + MAP_HEAD} picked={null} onPick={(name) => { if (name) view.pick(name, other); }}
                    lit={lit} onLit={setLit} large={large} home={home} onHome={() => view.swap("ru")}
                    extra={<button type="button" className="cvOpen" onClick={() => view.swap(other)}>открыть<Icon name="right" size={16} /></button>} />
                ) : (
                  <button type="button" className="cvSwap" aria-label={`Открыть карту «${PLACES[other]}», ${countEvents(there.length)}`} onClick={() => view.swap(other)}>
                    <span className="cvSwapHead">
                      <span className="cvTitle"><b>{PLACES[other]}</b><span>{countEvents(there.length)}</span></span><em>открыть<Icon name="right" size={16} /></em></span>
                    <AreaMap scope={other} list={there} height={top.small} picked={null} onPick={() => undefined} lit={[]} onLit={() => undefined} compact />
                  </button>
                )}
                <NearEvents list={mine ? side : here} total={(mine ? side : here).length} past={tab === "past"} look={top.look} count={top.count} width={top.side}
                  hands={hands} onAll={showAll} />
              </div>
            </div>
            <Ribbon list={shown} tab={tab} today={today} opened={open} onMonth={toggleMonth} onOpen={view.reveal} lit={lit} onLit={setLit} />
            {shown.length ? (
              <Months title={mine ? "Мои конференции" : "По месяцам"} list={shown} mine={mine} opened={open} onToggle={view.toggle} onAll={view.setOpen} hands={hands}
                exports={mine ? (
                  <>
                    {side.some((e) => e.starts_on) ? (
                      <a className="ghostButton compactButton" href={eventFileUrl("my.ics")} download><Icon name="calendar" size={16} />Выгрузить в календарь</a>
                    ) : null}
                    <a className="ghostButton compactButton" href={eventFileUrl("my.xlsx")} download><Icon name="table" size={16} />Выгрузить в таблицу</a>
                  </>
                ) : null} />
            ) : <div className="emptyState">По этим условиям мероприятий нет.</div>}
          </>
        )}
      </div>
      {canEdit ? (
        <EventForm form={form} all={events} themes={themes} countries={countries} today={today} onSave={data.save} onRemove={(e) => void remove(e)}
          onLate={(text) => data.say(text, "error")} onClose={() => setForm(null)} />
      ) : null}
      <Signup e={asked} today={today} email={email} onMark={data.mark} onClose={() => setSignup(null)}
        calendar={(e, look) => <a {...look} href={eventFileUrl(`${e.id}.ics`)} download />} />
    </section>
  );
}
