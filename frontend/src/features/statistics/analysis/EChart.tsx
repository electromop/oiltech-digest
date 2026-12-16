import { useEffect, useRef } from "react";
import { echarts } from "./chartsCore";
import type { ChartOption } from "./chartsCore";

export type ChartClick = { seriesType?: string; seriesIndex?: number; dataIndex: number; name?: string; value?: unknown;
  data?: unknown; componentType?: string; dataType?: string };

type Props = {
  // Настройки графика; функция получает ширину места: раскладка, зависящая от ширины, считается заново при её смене.
  option: ChartOption | ((width: number) => ChartOption);
  height: number;
  label: string;
  onClick?: (params: ChartClick) => void;
  className?: string;
};

// График ECharts в SVG. При смене настроек или ширины график создаётся заново: так анимация входа играет каждый раз,
// а отложенная подсказка прежнего графика не падает на уже снятом (у ECharts 5 такое бывает между resize и заменой).
export function EChart({ option, height, label, onClick, className }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const click = useRef(onClick);
  click.current = onClick;

  useEffect(() => {
    const element = ref.current;
    if (!element) return undefined;
    let chart: ReturnType<typeof echarts.init> | null = null;
    let width = element.clientWidth;
    const draw = () => {
      chart?.dispose();
      chart = echarts.init(element, undefined, { renderer: "svg" });
      chart.setOption(typeof option === "function" ? option(width || 600) : option);
      chart.on("click", (params) => click.current?.(params as unknown as ChartClick));
    };
    draw();
    let timer: number | undefined;
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => {
      if (!chart || element.clientWidth === width) return;
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        width = element.clientWidth;
        if (typeof option === "function") draw();
        else chart?.resize();
      }, 150);
    });
    observer?.observe(element);
    return () => {
      window.clearTimeout(timer);
      observer?.disconnect();
      chart?.dispose();
    };
  }, [option]);

  return <div ref={ref} className={className} style={{ height }} role="img" aria-label={label} />;
}
