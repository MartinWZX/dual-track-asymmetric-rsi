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
  const initialHeightRef = useRef(height);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return;
    }

    const hasBox = el.clientWidth > 0 && el.clientHeight > 0;
    const instance = echarts.init(el, undefined, {
      renderer: "svg",
      ...(hasBox ? {} : { width: 640, height: initialHeightRef.current }),
    });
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
      if (el.clientWidth > 0 && el.clientHeight > 0) {
        instance.resize({ width: el.clientWidth, height: el.clientHeight });
      }
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      instance.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const el = containerRef.current;
    if (chartRef.current && el) {
      const w = el.clientWidth > 0 ? el.clientWidth : 640;
      chartRef.current.resize({ width: w, height });
    }
  }, [height]);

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
