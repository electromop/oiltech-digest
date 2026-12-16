import type { PeriodStats } from "../../../api/types";
import { FeedCard, InterestCard, SourcesCard, ThemesCard, Trends } from "../StatsMore";
import pageStyles from "../Statistics.module.css";
import { FiltersNote } from "./WorkTab";

// «Подробно»: прежние блоки «Статистики» как были: динамика по интервалам, путь статьи ленты, источники и темы
// таблицами, интерес и общества. Считаются за весь период, фильтры сверху на них не действуют.
export function MoreTab({ data, filtered }: { data: PeriodStats; filtered: boolean }) {
  return (
    <div className={pageStyles.body}>
      {filtered && <FiltersNote />}
      <Trends data={data} />
      <div className={pageStyles.grid2}>
        <FeedCard data={data} />
        <SourcesCard data={data} />
      </div>
      <div className={pageStyles.grid2}>
        <ThemesCard data={data} />
        <InterestCard data={data} />
      </div>
    </div>
  );
}
