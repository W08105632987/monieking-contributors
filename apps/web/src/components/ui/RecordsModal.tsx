import { useEffect, useState, type ReactNode } from 'react'
import { X } from 'lucide-react'

/** A full-page window for long lists: the page behind keeps a short preview, this holds everything, a few at a time. */
export function RecordsModal({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  useEffect(() => {
    if (!open) return
    const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [open, onClose])
  if (!open) return null
  return (
    <div role="dialog" aria-label={title} className="fixed inset-0 z-[10001] flex flex-col bg-green-50 dark:bg-night-800">
      <header className="flex items-center justify-between gap-3 border-b border-green-100 bg-white px-4 py-3 dark:border-night-500 dark:bg-night-700">
        <h2 className="truncate text-base font-extrabold text-green-900 dark:text-white">{title}</h2>
        <button onClick={onClose} aria-label="Close" className="rounded-full bg-green-50 p-2 dark:bg-night-600"><X className="h-4 w-4 text-green-700 dark:text-night-100" /></button>
      </header>
      <div className="flex-1 space-y-3 overflow-y-auto px-4 py-4">{children}</div>
    </div>
  )
}

/** Shows the first `preview` rows, a "View all" button, and the full paged list inside a RecordsModal. */
export function PreviewList<T>({ items, title, preview = 3, page = 15, render }: { items: T[]; title: string; preview?: number; page?: number; render: (x: T) => ReactNode }) {
  const [open, setOpen] = useState(false)
  const [n, setN] = useState(page)
  return (
    <>
      <div className="space-y-3">{items.slice(0, preview).map(render)}</div>
      {items.length > preview && (
        <button onClick={() => { setN(page); setOpen(true) }} className="mt-3 w-full rounded-xl border border-green-200 bg-white py-2.5 text-xs font-extrabold text-green-800 dark:border-night-400 dark:bg-night-700 dark:text-night-100">View all {items.length}</button>
      )}
      <RecordsModal open={open} onClose={() => setOpen(false)} title={`${title} (${items.length})`}>
        {items.slice(0, n).map(render)}
        {items.length > n && <button onClick={() => setN((x) => x + page)} className="w-full rounded-xl border border-green-200 py-2.5 text-xs font-extrabold text-green-800 dark:border-night-400 dark:text-night-100">Show {Math.min(page, items.length - n)} more ({items.length - n} left)</button>}
      </RecordsModal>
    </>
  )
}
