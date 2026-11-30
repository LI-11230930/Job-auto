import { useEffect, useRef } from 'react'
import * as echarts from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { cn } from '../../lib/utils'

echarts.use([LineChart, GridComponent, TooltipComponent, CanvasRenderer])

interface EChartBoxProps {
  option: echarts.EChartsCoreOption
  className?: string
  height?: number | string
}

export function EChartBox({ option, className, height = 240 }: EChartBoxProps) {
  const hostRef = useRef<HTMLDivElement | null>(null)
  const chartRef = useRef<echarts.ECharts | null>(null)

  useEffect(() => {
    const el = hostRef.current
    if (!el) return
    const instance = echarts.init(el, undefined, { renderer: 'canvas' })
    chartRef.current = instance

    const ro = new ResizeObserver(() => {
      instance.resize()
    })
    ro.observe(el)

    return () => {
      ro.disconnect()
      instance.dispose()
      chartRef.current = null
    }
  }, [])

  useEffect(() => {
    if (!chartRef.current) return
    chartRef.current.setOption(option, { notMerge: true })
  }, [option])

  return (
    <div
      ref={hostRef}
      className={cn('w-full', className)}
      style={{ height: typeof height === 'number' ? `${height}px` : height }}
    />
  )
}
