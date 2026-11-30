import { useEffect, useRef, useState } from 'react'
import * as pdfjsLib from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { ZoomIn, ZoomOut, Maximize2, ExternalLink, Download, Loader2 } from 'lucide-react'

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl

interface PdfCanvasViewerProps {
  url: string
  downloadUrl: string
  title?: string
}

export function PdfCanvasViewer({ url, downloadUrl, title = 'A4 单页定制简历' }: PdfCanvasViewerProps) {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const [zoomMul, setZoomMul] = useState(1)
  const [loading, setLoading] = useState(true)
  const [fallbackIframe, setFallbackIframe] = useState(false)
  const [pageInfo, setPageInfo] = useState<string>('1 / 1')

  useEffect(() => {
    setZoomMul(1)
  }, [url])

  useEffect(() => {
    let cancelled = false
    let renderTask: { cancel: () => void } | null = null

    async function renderPdf() {
      setLoading(true)
      setFallbackIframe(false)
      try {
        const res = await fetch(url)
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        const buf = await res.arrayBuffer()
        if (cancelled) return

        const doc = await pdfjsLib.getDocument({ data: buf }).promise
        if (cancelled) return
        setPageInfo(`1 / ${doc.numPages}`)
        const page = await doc.getPage(1)
        if (cancelled) return

        const host = containerRef.current
        const canvas = canvasRef.current
        if (!host || !canvas) return

        const baseVp = page.getViewport({ scale: 1 })
        const availW = Math.max(260, host.clientWidth - 28)
        const availH = Math.max(320, host.clientHeight - 28)
        const fitScale = Math.min(availW / baseVp.width, availH / baseVp.height)
        const cssScale = fitScale * zoomMul
        const dpr = Math.min(window.devicePixelRatio || 1, 2.5)

        const vp = page.getViewport({ scale: cssScale * dpr })
        canvas.width = Math.floor(vp.width)
        canvas.height = Math.floor(vp.height)
        canvas.style.width = `${Math.floor(baseVp.width * cssScale)}px`
        canvas.style.height = `${Math.floor(baseVp.height * cssScale)}px`

        const ctx = canvas.getContext('2d')
        if (!ctx) throw new Error('No 2D context')
        renderTask = page.render({ canvasContext: ctx, viewport: vp, canvas })
        await (renderTask as unknown as { promise: Promise<void> }).promise
      } catch {
        if (!cancelled) setFallbackIframe(true)
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    void renderPdf()
    return () => {
      cancelled = true
      try {
        renderTask?.cancel()
      } catch {
        // ignore cancel
      }
    }
  }, [url, zoomMul])

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
      {/* Studio Toolbar */}
      <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-4 py-2.5 text-[12px]">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-[var(--text-primary)]">{title}</span>
          <span className="rounded-md bg-[var(--bg-surface-2)] px-1.5 py-0.5 font-mono-num text-[11px] text-[var(--text-muted)] border border-[var(--border-subtle)]">
            {pageInfo}
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          <div className="flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5">
            <button
              type="button"
              onClick={() => setZoomMul((z) => Math.max(0.7, Number((z - 0.15).toFixed(2))))}
              title="缩小"
              className="rounded p-1 text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              <ZoomOut className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setZoomMul(1)}
              title="适配整页"
              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono-num text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              <Maximize2 className="h-3 w-3" />
              {Math.round(zoomMul * 100)}%
            </button>
            <button
              type="button"
              onClick={() => setZoomMul((z) => Math.min(1.8, Number((z + 0.15).toFixed(2))))}
              title="放大"
              className="rounded p-1 text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              <ZoomIn className="h-3.5 w-3.5" />
            </button>
          </div>

          <a
            href={url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 py-1 text-[11.5px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            <ExternalLink className="h-3 w-3" />
          </a>
          <a
            href={downloadUrl}
            className="inline-flex items-center gap-1 rounded-lg bg-[var(--accent)] px-2.5 py-1 text-[11.5px] font-medium text-white hover:bg-[var(--accent-hover)]"
          >
            <Download className="h-3 w-3" />
            下载 PDF
          </a>
        </div>
      </div>

      {/* Matte A4 Desk */}
      <div
        ref={containerRef}
        className="relative flex flex-1 items-center justify-center overflow-auto bg-[var(--bg-pdf-desk)] p-3.5"
      >
        {loading && (
          <div className="absolute inset-0 z-10 flex items-center justify-center bg-[var(--bg-pdf-desk)]/60">
            <Loader2 className="h-5 w-5 animate-spin text-[var(--accent)]" />
          </div>
        )}

        {fallbackIframe ? (
          <iframe
            src={`${url}#toolbar=0&navpanes=0&view=FitH`}
            title={title}
            className="h-full w-full rounded-lg bg-white shadow-2xl"
          />
        ) : (
          <canvas
            ref={canvasRef}
            className="rounded-md bg-white shadow-[0_20px_50px_rgba(0,0,0,0.42)] ring-1 ring-black/10"
          />
        )}
      </div>
    </div>
  )
}
