import { runDownload } from '@/lib/download'

/**
 * Renders a DOM node (the receipt card) to a PNG and PDF. Both live here
 * so PaymentReceipt.tsx can offer "user decides how they want to export"
 * without duplicating the canvas-capture step for each format — capture
 * once, branch on output type.
 *
 * scale:2 matches typical device pixel ratios so the exported image isn't
 * soft/blurry when shared to WhatsApp at full size.
 */
async function captureNode(node: HTMLElement): Promise<HTMLCanvasElement> {
  // Loaded only when someone actually exports a receipt, so these two large libraries never slow down normal pages.
  const html2canvas = (await import('html2canvas')).default
  return html2canvas(node, {
    scale: 2,
    backgroundColor: null,   // preserves the receipt's own light/dark background rather than forcing white
    useCORS: true,
  })
}

export async function exportReceiptAsPng(node: HTMLElement, filename: string): Promise<void> {
  await runDownload(`${filename}.png`, async (report) => {
    report(15)
    const canvas = await captureNode(node)
    report(75)
    const blob: Blob | null = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png', 1.0))
    if (!blob) throw new Error('Could not generate the receipt image')
    return blob
  }, 'Preparing your receipt')
}

export async function exportReceiptAsPdf(node: HTMLElement, filename: string): Promise<void> {
  await runDownload(`${filename}.pdf`, async (report) => {
    report(15)
    const canvas = await captureNode(node)
    report(60)
    const imgData = canvas.toDataURL('image/png', 1.0)

    // Size the PDF page to the receipt's own aspect ratio (tall, receipt-like)
    // rather than forcing it onto a fixed A4 — a wide gutter of white space
    // around a narrow receipt looks like an export bug, not a real document.
    const widthMm = 100
    const heightMm = (canvas.height / canvas.width) * widthMm
    const { jsPDF } = await import('jspdf')
    const pdf = new jsPDF({ orientation: 'portrait', unit: 'mm', format: [widthMm, heightMm] })
    pdf.addImage(imgData, 'PNG', 0, 0, widthMm, heightMm)
    report(90)
    return pdf.output('blob')
  }, 'Preparing your receipt')
}

/**
 * WHY RECEIPTS FAILED TO SHARE: browsers only open the share sheet within a few seconds of the tap. Drawing the receipt takes
 * longer than that on a phone, so by the time we called navigator.share() the tap had expired and the browser refused.
 * The fix is to draw the receipt BEFORE the tap (while the person is looking at it), keep it, and share instantly on the tap.
 * If the tap still expires, we say "ready, tap again" and the second tap is instant, instead of showing an error.
 */
export interface PreparedReceipt {
  canvas: HTMLCanvasElement
  png: File
  /** The PDF, built once per width and kept. */
  pdf: (widthMm: number) => Promise<File>
}

const prepared = new WeakMap<HTMLElement, { key: string; p: Promise<PreparedReceipt | null> }>()

/** Draws the receipt once and keeps it. Asking again for an unchanged receipt returns the same result; a changed receipt (status moved on) is drawn again. */
export function prepareReceipt(node: HTMLElement, base: string, background: string | null = null): Promise<PreparedReceipt | null> {
  const key = `${base}|${background}|${node.innerText}`
  const hit = prepared.get(node)
  if (hit && hit.key === key) return hit.p
  const p = (async (): Promise<PreparedReceipt | null> => {
    try {
      try { await document.fonts?.ready } catch { /* older browsers */ }
      const html2canvas = (await import('html2canvas')).default
      const canvas = await html2canvas(node, { scale: 2, backgroundColor: background, useCORS: true })
      const blob: Blob | null = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png', 1.0))
      if (!blob) return null
      const pdfs = new Map<number, Promise<File>>()
      return {
        canvas,
        png: new File([blob], `${base}.png`, { type: 'image/png' }),
        pdf: (widthMm: number) => {
          if (!pdfs.has(widthMm)) pdfs.set(widthMm, (async () => {
            const { jsPDF } = await import('jspdf')
            const heightMm = (canvas.height / canvas.width) * widthMm
            const doc = new jsPDF({ orientation: 'portrait', unit: 'mm', format: [widthMm, heightMm] })
            doc.addImage(canvas.toDataURL('image/png', 1.0), 'PNG', 0, 0, widthMm, heightMm)
            return new File([doc.output('blob')], `${base}.pdf`, { type: 'application/pdf' })
          })())
          return pdfs.get(widthMm)!
        },
      }
    } catch {
      return null
    }
  })()
  prepared.set(node, { key, p })
  p.then((r) => { if (!r && prepared.get(node)?.p === p) prepared.delete(node) })   // a failed attempt is never remembered
  return p
}

export function saveFile(file: File): void {
  const url = URL.createObjectURL(file)
  const a = document.createElement('a')
  a.href = url
  a.download = file.name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

/**
 * shared    the native share sheet took it
 * cancelled the person closed the share sheet (not an error)
 * retry     the browser refused because the tap was too old; the file is ready, so one more tap will work instantly
 * saved     this browser cannot share files, so the file was saved to the device instead
 */
export type ShareOutcome = 'shared' | 'cancelled' | 'retry' | 'saved'

export async function deliverFile(file: File, title = 'MonieKing Receipt'): Promise<ShareOutcome> {
  if (typeof navigator.share === 'function' && navigator.canShare?.({ files: [file] })) {
    try {
      await navigator.share({ files: [file], title })
      return 'shared'
    } catch (err) {
      const name = (err as Error)?.name
      if (name === 'AbortError') return 'cancelled'
      if (name === 'NotAllowedError') return 'retry'
      // anything else: fall through and save it, so the person still gets their receipt
    }
  }
  saveFile(file)
  return 'saved'
}

/** Share the receipt as an image. Returns what happened so the caller can say the right thing. */
export async function shareReceipt(node: HTMLElement, filename: string): Promise<'shared' | 'downloaded' | 'cancelled' | 'retry'> {
  const ready = await prepareReceipt(node, filename)
  if (!ready) throw new Error('Could not generate receipt image')
  const out = await deliverFile(ready.png)
  return out === 'saved' ? 'downloaded' : out
}
