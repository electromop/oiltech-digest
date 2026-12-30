import type { EventSignal, IndustryEvent } from "../../api/industryEvents";

// Что умеют строки и карточки мероприятий: одно и то же на компьютере и в телефоне.
export type Hands = {
  // Все записи раздела: по ним строка находит выпуск другого года.
  all: IndustryEvent[];
  today: string;
  canEdit: boolean;
  phone: boolean;
  // Мероприятия, подсвеченные на карте, ленте и в списке разом.
  lit: number[];
  onLit: (ids: number[]) => void;
  onOpen: (e: IndustryEvent) => void;
  onEdit: (e: IndustryEvent) => void;
  onSignup: (e: IndustryEvent) => void;
  onUnmark: (e: IndustryEvent) => void;
  // Сигналы прошедшего мероприятия с сервера.
  signals: (id: number) => Promise<EventSignal[]>;
  // В кабинете карточка открывается в «Ленте», на сайте ссылкой (null).
  onCard: ((signal: EventSignal) => void) | null;
};
