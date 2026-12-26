import { useCallback, useEffect, useRef, useState } from 'react'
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
  const [hover, point] = useState(false),
    [focus, tab] = useState(false),
    [hidden, hide] = useState(document.hidden)
  useEffect(() => {
    const visibility = () => hide(document.hidden)
    document.addEventListener('visibilitychange', visibility)
    return () => document.removeEventListener('visibilitychange', visibility)
  }, [])
  useEffect(() => {
    if (!hover && !focus && !hidden) {
      const timer = setTimeout(() => dismiss(note.id), 4000)
      return () => clearTimeout(timer)
    }
  }, [hover, focus, hidden, dismiss, note])
  return (
    <div
      className={note.warning ? 'toast caution' : 'toast'}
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
