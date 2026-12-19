/* The case, rendered by us rather than by the browser.
 *
 * The lab used to frame the streamed file in Chrome's own PDF viewer. That
 * viewer ships a download button and a print button in its toolbar, and the
 * pane beneath it says "Licensed to your school. Do not redistribute." —
 * offering a one-click copy under that line is the wrong invitation. Chrome
 * gives no way to hide those two buttons alone: the only lever is
 * `#toolbar=0`, which takes the page numbers and the zoom with it.
 *
 * So the toolbar here is ours. pdf.js draws each page to a canvas and we show
 * paging and zoom, and nothing else.
 *
 * TWO THINGS THIS IS NOT:
 *
 * 1. **It is not protection.** The file is still streamed to the browser, and
 *    anyone who opens the network tab can keep it. This removes the
 *    affordance, not the capability. Licensing is carried by the session check
 *    on the endpoint and by what the student agreed to, not by a missing
 *    button.
 * 2. **It is not a reconstruction.** The bytes drawn here are the original
 *    file's own pages. Nothing is re-laid-out, which is the same reason
 *    extraction never tries to rebuild layout.
 *
 * The file is fetched through `apiFetchBlob`, not by pdf.js itself: every
 * request to the API has to carry `X-Requested-With` for the server's CSRF
 * gate, and pdf.js's own fetch would not.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import * as pdfjs from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'

import { Icon } from './Icons.jsx'
import { Spinner, Strip } from './ui.jsx'
import { apiFetchBlob } from '../lib/api.js'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

// Beyond 2x the extra canvas pixels are invisible and the memory is not.
const MAX_DPR = 2
// Safari refuses a canvas over ~16.7M pixels and gives back a blank one rather
// than an error, so a zoomed-in page has to stay under it even if that costs
// some sharpness.
const MAX_CANVAS_PX = 16_000_000
const ZOOMS = [0.5, 0.67, 0.8, 1, 1.25, 1.5, 2, 3]
// How far outside the viewport a page is still worth holding as pixels. One
// screen either way keeps scrolling smooth; past that the canvas is released,
// because seventeen full-page canvases is a quarter of a gigabyte.
const KEEP_MARGIN = '900px'

/* One page: a correctly sized box always, pixels only while near the viewport.
 *
 * The box is sized from the page's own viewport before anything is drawn, so
 * the scrollbar is honest from the first frame and the view does not jump as
 * pages paint. */
function PdfPage({ pdf, pageNumber, scale, root }) {
  const box = useRef(null)
  const canvas = useRef(null)
  const [near, setNear] = useState(false)

  const page = pdf.pageSizes[pageNumber - 1]
  const width = Math.round(page.width * scale)
  const height = Math.round(page.height * scale)

  useEffect(() => {
    const el = box.current
    if (!el || !root) return undefined
    const observer = new IntersectionObserver(
      ([entry]) => setNear(entry.isIntersecting),
      { root, rootMargin: KEEP_MARGIN },
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [root])

  useEffect(() => {
    const el = canvas.current
    if (!near || !el) return undefined
    let task = null
    let cancelled = false
    const area = page.width * page.height * scale * scale
    const dpr = Math.min(window.devicePixelRatio || 1, MAX_DPR, Math.sqrt(MAX_CANVAS_PX / area))

    ;(async () => {
      const p = await pdf.doc.getPage(pageNumber)
      if (cancelled) return
      const viewport = p.getViewport({ scale: scale * dpr })
      el.width = Math.round(viewport.width)
      el.height = Math.round(viewport.height)
      task = p.render({ canvas: el, viewport })
      try {
        await task.promise
      } catch (err) {
        // A cancelled render is the expected outcome of scrolling or zooming
        // away mid-paint, not a failure anybody needs to hear about.
        if (err?.name !== 'RenderingCancelledException') throw err
      }
    })()

    return () => {
      cancelled = true
      task?.cancel()
      // Releasing the backing store is what keeps a long case affordable; a
      // zero-sized canvas is a few bytes.
      el.width = 0
      el.height = 0
    }
  }, [near, pdf, pageNumber, scale, page.width, page.height])

  return (
    <div
      ref={box}
      data-page={pageNumber}
      className="relative mx-auto bg-white shadow-sm ring-1 ring-slate-200"
      style={{ width, height }}
    >
      {near && <canvas ref={canvas} className="block h-full w-full" />}
    </div>
  )
}

export function CasePdf({ path, label = 'The case document' }) {
  /* One piece of state carrying the path it belongs to, rather than a pdf, an
   * error and an effect that clears them both. Derived this way, a change of
   * path shows the spinner on the very same render that asks for it — no
   * cascade, and no frame where the old case is on screen under the new
   * title. */
  const [loaded, setLoaded] = useState({ path: null, pdf: null, error: null })
  const pdf = loaded.path === path ? loaded.pdf : null
  const error = loaded.path === path ? loaded.error : null
  // null means "fit the width", which is what a case wants on first sight and
  // what the pane is too narrow to get any other way.
  const [zoom, setZoom] = useState(null)
  const [fitScale, setFitScale] = useState(1)
  const [current, setCurrent] = useState(1)
  const scroller = useRef(null)
  // State, not a ref: the page children need a re-render once the scroll
  // element exists so their observers can attach to it.
  const [root, setRoot] = useState(null)

  useEffect(() => {
    let cancelled = false
    let doc = null

    ;(async () => {
      try {
        const blob = await apiFetchBlob(path)
        const data = new Uint8Array(await blob.arrayBuffer())
        if (cancelled) return
        doc = await pdfjs.getDocument({ data }).promise
        if (cancelled) return
        // Every page's unscaled size up front, so each box is right before it
        // is drawn. Cases are tens of pages, not thousands.
        const pageSizes = []
        for (let n = 1; n <= doc.numPages; n += 1) {
          const p = await doc.getPage(n)
          const v = p.getViewport({ scale: 1 })
          pageSizes.push({ width: v.width, height: v.height })
        }
        if (cancelled) return
        setLoaded({ path, pdf: { doc, pages: doc.numPages, pageSizes }, error: null })
      } catch (err) {
        if (!cancelled) {
          setLoaded({ path, pdf: null, error: err?.message || 'The case could not be opened.' })
        }
      }
    })()

    return () => {
      cancelled = true
      doc?.destroy()
    }
  }, [path])

  // Fit-to-width, kept true as the pane resizes — which it does every time the
  // student goes full screen, or turns their tablet.
  useLayoutEffect(() => {
    const el = scroller.current
    if (!el || !pdf) return undefined
    const measure = () => {
      // 32px of gutter either side of the page, matching the padding below.
      const usable = Math.max(el.clientWidth - 32, 120)
      setFitScale(usable / pdf.pageSizes[0].width)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [pdf])

  const scale = zoom ?? fitScale

  // Which page the student is actually reading: the last one whose top edge is
  // above the middle of the viewport.
  const onScroll = useCallback(() => {
    const el = scroller.current
    if (!el) return
    const middle = el.scrollTop + el.clientHeight / 2
    const boxes = el.querySelectorAll('[data-page]')
    let n = 1
    for (const box of boxes) {
      if (box.offsetTop <= middle) n = Number(box.dataset.page)
      else break
    }
    setCurrent(n)
  }, [])

  /* Stable, so React does not detach and re-attach it on every commit --
   * which would mean setRoot(null) then setRoot(el) each time, and the page
   * observers tearing down underneath a scroll. */
  const attachScroller = useCallback((el) => {
    scroller.current = el
    setRoot(el)
  }, [])

  function goTo(n) {
    const el = scroller.current
    if (!el || !pdf) return
    const target = Math.min(Math.max(n, 1), pdf.pages)
    const box = el.querySelector(`[data-page="${target}"]`)
    if (box) el.scrollTo({ top: box.offsetTop - 16, behavior: 'smooth' })
  }

  function stepZoom(direction) {
    const from = scale
    const next =
      direction > 0
        ? ZOOMS.find((z) => z > from + 0.01)
        : [...ZOOMS].reverse().find((z) => z < from - 0.01)
    if (next) setZoom(next)
  }

  if (error) return <Strip tone="danger">{error}</Strip>
  if (!pdf) return <Spinner label="Opening the case…" />

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-lg border border-slate-200">
      <div className="flex flex-none flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-2 py-1.5">
        <div className="flex items-center gap-1">
          <ToolButton onClick={() => goTo(current - 1)} disabled={current <= 1} title="Previous page">
            <Icon name="chevron" className="h-3.5 w-3.5 rotate-180" />
          </ToolButton>
          <span className="tvx-nums px-1 text-xs text-slate-600">
            {current} / {pdf.pages}
          </span>
          <ToolButton
            onClick={() => goTo(current + 1)}
            disabled={current >= pdf.pages}
            title="Next page"
          >
            <Icon name="chevron" className="h-3.5 w-3.5" />
          </ToolButton>
        </div>
        <div className="flex items-center gap-1">
          <ToolButton onClick={() => stepZoom(-1)} disabled={scale <= ZOOMS[0]} title="Zoom out">
            <span className="text-sm leading-none">−</span>
          </ToolButton>
          <ToolButton
            onClick={() => setZoom(null)}
            title="Fit the page to the width"
            className="tvx-nums px-1.5 text-xs"
          >
            {zoom === null ? 'Fit' : `${Math.round(scale * 100)}%`}
          </ToolButton>
          <ToolButton
            onClick={() => stepZoom(1)}
            disabled={scale >= ZOOMS[ZOOMS.length - 1]}
            title="Zoom in"
          >
            <span className="text-sm leading-none">+</span>
          </ToolButton>
        </div>
      </div>

      <div
        ref={attachScroller}
        onScroll={onScroll}
        aria-label={label}
        className="relative min-h-0 flex-1 space-y-4 overflow-auto bg-slate-100 p-4"
      >
        {Array.from({ length: pdf.pages }, (_, i) => (
          <PdfPage key={i + 1} pdf={pdf} pageNumber={i + 1} scale={scale} root={root} />
        ))}
      </div>
    </div>
  )
}

function ToolButton({ children, className = '', ...props }) {
  return (
    <button
      type="button"
      className={`flex h-6 min-w-6 items-center justify-center rounded border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-100 hover:text-slate-800 disabled:cursor-default disabled:opacity-40 disabled:hover:bg-white ${className}`}
      {...props}
    >
      {children}
    </button>
  )
}
