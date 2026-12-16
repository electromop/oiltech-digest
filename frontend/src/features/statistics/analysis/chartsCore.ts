// ECharts только нужными частями: этот файл и графики грузятся отдельным куском вместе с экраном «Статистика»;
// карта мира и её данные своим куском при открытии вкладки «Карта мира» (MapTab).
import * as echarts from "echarts/core";
import { CustomChart, FunnelChart, HeatmapChart, PieChart, ScatterChart } from "echarts/charts";
import { GraphicComponent, GridComponent, PolarComponent, TooltipComponent, VisualMapComponent } from "echarts/components";
import { LabelLayout } from "echarts/features";
import { SVGRenderer } from "echarts/renderers";

echarts.use([CustomChart, FunnelChart, HeatmapChart, PieChart, ScatterChart, GraphicComponent, GridComponent, PolarComponent,
  TooltipComponent, VisualMapComponent, LabelLayout, SVGRenderer]);

export { echarts };
export type ChartOption = echarts.EChartsCoreOption;
