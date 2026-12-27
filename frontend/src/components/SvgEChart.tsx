import React, { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { BarChart, LineChart, ScatterChart } from "echarts/charts";
import {
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TitleComponent,
  TooltipComponent,
} from "echarts/components";
import { SVGRenderer } from "echarts/renderers";

echarts.use([
  ScatterChart,
  BarChart,
  LineChart,
  TitleComponent,
  TooltipComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  SVGRenderer,
]);

export interface SvgEChartProps {
  option: EChartsCoreOption;
  height?: number;
  testId: string;
  ariaLabel: string;
  onPointClick?: (params: { dataIndex: number; seriesName?: string; data?: unknown }) => void;
}

export function SvgEChart({
  option,
  height = 300,
  testId,
  ariaLabel,
  onPointClick,
}: SvgEChartProps): React.JSX.Element {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.EChartsType | null>(null);
  const clickRef = useRef(onPointClick);
  clickRef.current = onPointClick;

  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return;
    }

    const instance = echarts.init(el, undefined, { renderer: "svg" });
    chartRef.current = instance;

    instance.on("click", (params) => {
      if (clickRef.current) {
        clickRef.current({
          dataIndex: params.dataIndex,
          seriesName: params.seriesName,
          data: params.data,
        });
      }
    });

    const observer = new ResizeObserver(() => {
      instance.resize();
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      instance.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (chartRef.current) {
      chartRef.current.setOption(option, { notMerge: true });
    }
  }, [option]);

  return (
    <div
      ref={containerRef}
      data-testid={testId}
      aria-label={ariaLabel}
      role="img"
      style={{ height: `${height}px`, width: "100%" }}
    />
  );
}

export default SvgEChart;
