import { useMemo, useRef, useState } from 'react'
import type { EChartsOption } from 'echarts'
import { BarChart, CandlestickChart, LineChart } from 'echarts/charts'
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkPointComponent,
  TooltipComponent,
} from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import ReactEChartsCore from 'echarts-for-react/lib/core'
import { Minus, Plus } from 'lucide-react'
import type { Bar, Trade } from './types'

echarts.use([
  BarChart,
  CandlestickChart,
  LineChart,
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkPointComponent,
  TooltipComponent,
  CanvasRenderer,
])

type Props = {
  bars: Bar[]
  trades: Trade[]
  scopeKey: string
}

type ZoomEvent = {
  start?: number
  end?: number
  batch?: Array<{ start?: number; end?: number }>
}

const line = (name: string, data: Array<number | null>, color: string, axis = 0) => ({
  name,
  type: 'line' as const,
  data,
  xAxisIndex: axis,
  yAxisIndex: axis,
  showSymbol: false,
  connectNulls: false,
  smooth: false,
  lineStyle: { width: 1.15, color },
  emphasis: { disabled: true },
})

export default function TradingChart({ bars, trades, scopeKey }: Props) {
  const zoomWindow = useRef<{ start: number; end: number } | null>(null)
  const zoomScope = useRef(scopeKey)
  const [zoomVersion, setZoomVersion] = useState(0)
  if (zoomScope.current !== scopeKey) {
    zoomScope.current = scopeKey
    zoomWindow.current = null
  }

  const onEvents = useMemo(
    () => ({
      datazoom: (event: ZoomEvent) => {
        const zoom = event.batch?.[0] ?? event
        if (typeof zoom.start === 'number' && typeof zoom.end === 'number') {
          zoomWindow.current = { start: zoom.start, end: zoom.end }
        }
      },
    }),
    [],
  )

  const adjustZoom = (direction: 'in' | 'out') => {
    const current = zoomWindow.current ?? { start: bars.length > 150 ? 34 : 0, end: 100 }
    const currentSpan = current.end - current.start
    const targetSpan = Math.min(100, Math.max(8, currentSpan * (direction === 'in' ? 0.72 : 1.38)))

    let start: number
    let end: number
    if (current.end >= 98) {
      end = 100
      start = 100 - targetSpan
    } else {
      const center = (current.start + current.end) / 2
      start = Math.max(0, center - targetSpan / 2)
      end = Math.min(100, start + targetSpan)
      start = Math.max(0, end - targetSpan)
    }

    zoomWindow.current = { start, end }
    setZoomVersion((version) => version + 1)
  }

  const option = useMemo<EChartsOption>(() => {
    const dates = bars.map((bar) => bar.date)
    const volumeColors = bars.map((bar) => (bar.close >= bar.open ? '#d84f62' : '#26966d'))
    const tradeMarks = trades.map((trade) => ({
      name: trade.side === 'buy' ? '买入' : '卖出',
      coord: [trade.date, trade.price],
      value: `${trade.side === 'buy' ? 'B' : 'S'} ${trade.quantity.toLocaleString()}`,
      symbol: trade.side === 'buy' ? 'pin' : 'arrow',
      symbolRotate: trade.side === 'buy' ? 0 : 180,
      symbolSize: trade.side === 'buy' ? 42 : 34,
      itemStyle: { color: trade.side === 'buy' ? '#d84f62' : '#26966d' },
      label: { color: '#ffffff', fontSize: 10, fontWeight: 800 },
    }))

    const sharedXAxis = (gridIndex: number, labels = false) => ({
      type: 'category' as const,
      gridIndex,
      data: dates,
      boundaryGap: true,
      axisLine: { lineStyle: { color: '#d9ded7' } },
      axisTick: { show: false },
      axisLabel: {
        show: labels,
        hideOverlap: true,
        color: '#7a867f',
        fontSize: 10,
        margin: 12,
        formatter: (value: string) => value.slice(5),
      },
      splitLine: { show: false },
      axisPointer: { label: { backgroundColor: '#536f49', color: '#ffffff' } },
    })

    const sharedYAxis = (gridIndex: number, scale = true) => ({
      scale,
      gridIndex,
      position: 'right' as const,
      axisLine: { show: false },
      axisTick: { show: false },
      splitNumber: gridIndex === 0 ? 4 : gridIndex === 3 ? 3 : 2,
      axisLabel: {
        show: gridIndex === 0,
        hideOverlap: true,
        color: '#7a867f',
        fontSize: 9,
        margin: 7,
      },
      splitLine: { lineStyle: { color: '#e4e9e2', type: 'dashed' as const } },
    })

    const zoom = zoomWindow.current ?? { start: bars.length > 150 ? 34 : 0, end: 100 }
    return {
      animation: false,
      backgroundColor: 'transparent',
      legend: {
        top: 4,
        left: 8,
        itemWidth: 14,
        itemHeight: 2,
        textStyle: { color: '#68736c', fontSize: 10 },
        data: ['MA5', 'MA10', 'MA20', 'MA60'],
      },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross', crossStyle: { color: '#78847c' } },
        backgroundColor: 'rgba(255, 255, 253, .98)',
        borderColor: '#d5ddd3',
        textStyle: { color: '#26302a', fontFamily: 'ui-monospace, SFMono-Regular, monospace', fontSize: 11 },
        extraCssText: 'box-shadow: 0 14px 38px rgba(40,55,45,.14); border-radius: 5px;',
      },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      grid: [
        { left: 10, right: 62, top: 30, height: '44%' },
        { left: 10, right: 62, top: '51%', height: '11%' },
        { left: 10, right: 62, top: '66%', height: '12%' },
        { left: 10, right: 62, top: '82%', height: '12%' },
      ],
      xAxis: [sharedXAxis(0), sharedXAxis(1), sharedXAxis(2), sharedXAxis(3, true)],
      yAxis: [sharedYAxis(0), sharedYAxis(1), sharedYAxis(2), sharedYAxis(3, false)],
      dataZoom: [
        {
          type: 'inside',
          xAxisIndex: [0, 1, 2, 3],
          start: zoom.start,
          end: zoom.end,
          zoomOnMouseWheel: false,
          moveOnMouseWheel: false,
          moveOnMouseMove: true,
        },
      ],
      series: [
        {
          name: 'K线',
          type: 'candlestick',
          data: bars.map((bar) => [bar.open, bar.close, bar.low, bar.high]),
          itemStyle: {
            color: '#d84f62',
            color0: '#26966d',
            borderColor: '#d84f62',
            borderColor0: '#26966d',
          },
          markPoint: { data: tradeMarks, silent: true },
        },
        line('MA5', bars.map((bar) => bar.ma5), '#c89b32'),
        line('MA10', bars.map((bar) => bar.ma10), '#8970b2'),
        line('MA20', bars.map((bar) => bar.ma20), '#4285a3'),
        line('MA60', bars.map((bar) => bar.ma60), '#7d8982'),
        {
          name: '成交量',
          type: 'bar',
          xAxisIndex: 1,
          yAxisIndex: 1,
          data: bars.map((bar, index) => ({ value: bar.volume, itemStyle: { color: volumeColors[index], opacity: .62 } })),
          barMaxWidth: 8,
        },
        line('VMA5', bars.map((bar) => bar.volumeMa5), '#c89b32', 1),
        line('VMA20', bars.map((bar) => bar.volumeMa20), '#4285a3', 1),
        {
          name: 'MACD',
          type: 'bar',
          xAxisIndex: 2,
          yAxisIndex: 2,
          data: bars.map((bar) => ({
            value: bar.macdHist,
            itemStyle: { color: (bar.macdHist ?? 0) >= 0 ? '#d84f62' : '#26966d', opacity: .72 },
          })),
          barMaxWidth: 6,
        },
        line('DIF', bars.map((bar) => bar.macdDif), '#c89b32', 2),
        line('DEA', bars.map((bar) => bar.macdDea), '#4285a3', 2),
        line('K', bars.map((bar) => bar.kdjK), '#c89b32', 3),
        line('D', bars.map((bar) => bar.kdjD), '#4285a3', 3),
        line('J', bars.map((bar) => bar.kdjJ), '#9a628f', 3),
      ],
    }
  }, [bars, trades, scopeKey, zoomVersion])

  return (
    <>
      <div className="chart-zoom-controls" aria-label="K线缩放">
        <button type="button" aria-label="缩小K线" title="缩小" onClick={() => adjustZoom('out')}>
          <Minus size={14} />
        </button>
        <button type="button" aria-label="放大K线" title="放大" onClick={() => adjustZoom('in')}>
          <Plus size={14} />
        </button>
      </div>
      <ReactEChartsCore echarts={echarts} option={option} onEvents={onEvents} notMerge lazyUpdate className="market-chart" />
    </>
  )
}
