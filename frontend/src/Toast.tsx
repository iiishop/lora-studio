import { useCallback, useEffect, useRef, useState } from 'react'
import { durationMs } from './Motion'
import { CircleCheck, TriangleAlert, X } from 'lucide-react'

type Notice = { id: number; message: string; kind: string; warning: boolean }
export function useNotices() {
  const [notes, set] = useState<Notice[]>([])
  const next = useRef(0)
  const tell = useCallback((message: string, kind = 'project', warning = false) => {
    const item = { message, kind, warning, id: next.current++ }
    set((old) => [...old.filter((x) => x.kind !== kind), item].slice(-3))
  }, [])
  const dismiss = useCallback((id: number) => set((old) => old.filter((x) => x.id !== id)), [])
  return { notes, tell, dismiss, clear: () => set([]) }
}
export function Toast({ note, dismiss }: { note: Notice; dismiss: (id: number) => void }) {
  const gesture = useRef<{ x: number; y: number } | null>(null)
  const [dragging, drag] = useState(false)
  const [hover, point] = useState(false),
    [focus, tab] = useState(false),
    [hidden, hide] = useState(document.hidden)
  useEffect(() => {
    const visibility = () => hide(document.hidden)
    document.addEventListener('visibilitychange', visibility)
    return () => document.removeEventListener('visibilitychange', visibility)
  }, [])
  useEffect(() => {
    if (!dragging && !hover && !focus && !hidden) {
      const timer = setTimeout(() => dismiss(note.id), 4000)
      return () => clearTimeout(timer)
    }
  }, [dragging, hover, focus, hidden, dismiss, note])
  return (
    <div
      className={note.warning ? 'toast caution' : 'toast'}
      data-drag={dragging}
      onPointerDown={(e) => {
        if (e.button !== 0 || !e.isPrimary || (e.target as Element).closest('button')) return
        e.currentTarget.setPointerCapture(e.pointerId)
        gesture.current = { x: e.clientX, y: e.clientY }
        drag(true)
      }}
      onPointerMove={(e) => {
        const g = gesture.current
        if (!g) return
        const dx = e.clientX - g.x,
          dy = e.clientY - g.y
        if (Math.abs(dy) > Math.max(8, Math.abs(dx)))
          e.currentTarget.releasePointerCapture(e.pointerId)
        else e.currentTarget.style.transform = 'translateX(' + Math.max(0, dx) + 'px)'
      }}
      onPointerUp={(e) => {
        const el = e.currentTarget
        if (!gesture.current || e.clientX - gesture.current.x <= el.offsetWidth / 3) return
        const media = window.matchMedia('(prefers-reduced-motion: reduce)')
        if (media.matches) {
          dismiss(note.id)
          return
        }
        const out = el.animate(
          [
            { transform: el.style.transform, opacity: 1 },
            { transform: 'translateX(100%)', opacity: 0 },
          ],
          {
            duration: durationMs(getComputedStyle(el), '--fast'),
            easing: getComputedStyle(el).getPropertyValue('--out'),
          },
        )
        const end = () => out.finish()
        media.addEventListener('change', end)
        out.finished.then(
          () => {
            media.removeEventListener('change', end)
            dismiss(note.id)
          },
          () => media.removeEventListener('change', end),
        )
      }}
      onLostPointerCapture={(e) => {
        gesture.current = null
        drag(false)
        e.currentTarget.style.transform = ''
      }}
      onPointerEnter={() => point(true)}
      onPointerLeave={() => point(false)}
      onFocus={() => tab(true)}
      onBlur={() => tab(false)}
    >
      {note.warning ? <TriangleAlert /> : <CircleCheck />}
      {note.message}
      <button aria-label="关闭提示" className="quiet" onClick={() => dismiss(note.id)}>
        <X />
      </button>
    </div>
  )
}
