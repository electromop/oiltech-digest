// Страница под экраном поверх неё не прокручивается. Экранов бывает два сразу (карточка сигнала над списком уведомлений), и
// закрыть их могут в любом порядке: запирает первый, отпирает последний.
let locks = 0;
let before = "";

export function lockScroll(): () => void {
  if (!locks) {
    before = document.body.style.overflow;
    document.body.style.overflow = "hidden";
  }
  locks += 1;
  let held = true;
  return () => {
    if (!held) return;
    held = false;
    locks -= 1;
    if (!locks) document.body.style.overflow = before;
  };
}
