import { useRef, useState, useEffect, useEffectEvent } from 'react'
import { single } from '../Shortcuts'
import { Maximize2, Minimize2, ZoomIn, ZoomOut } from 'lucide-react'

export const fit = { scale: 1, x: 0.5, y: 0.5 }
export type View = typeof fit
export function constrain(view: View) {
  const scale = Math.min(12, Math.max(1, view.scale))
  const edge = 0.5 / scale
  const clamp = (v: number) => Math.max(edge, Math.min(1 - edge, v))
  return { scale, x: clamp(view.x), y: clamp(view.y) }
}

export function Viewport({
  src,
  name,
  view,
  change,
  expanded,
  toggle,
  empty,
}: {
  src?: string
  name: string
  view: View
  change: (v: View) => void
  expanded: boolean
  toggle: (button: HTMLButtonElement) => void
  empty: string
}) {
  const [loaded, set] = useState<{ width: number; height: number } | 'error'>()
  const [dragging, drag] = useState(false)
  const start = useRef({ x: 0, y: 0, view: fit })
  const { scale, x, y } = view
  const zoom = (by: number) => change({ ...view, scale: scale * by })
  const expandButton = useRef<HTMLButtonElement>(null)
  const root = useRef<HTMLDivElement>(null)
  const wheelEnd = useRef<number>(undefined)
  const wheel = useEffectEvent((e: WheelEvent) => {
    if (!ready || e.ctrlKey || e.metaKey || e.shiftKey || e.deltaY === 0) return
    if (document.activeElement !== root.current) return
    e.preventDefault()
    const pair = root.current?.closest('.compare-pair')
    if (pair) {
      pair.setAttribute('data-wheel', 'true')
      clearTimeout(wheelEnd.current)
      wheelEnd.current = window.setTimeout(() => pair.removeAttribute('data-wheel'), 120)
    }
    zoom(e.deltaY < 0 ? 1.12 : 1 / 1.12)
  })
  useEffect(() => {
    const el = root.current!
    el.addEventListener('wheel', wheel, { passive: false })
    return () => el.removeEventListener('wheel', wheel)
  }, [])
  const ready = src && loaded && loaded !== 'error'
  return (
    <>
      <div
        className="sample-view"
        ref={root}
        tabIndex={0}
        title="点击聚焦后滚轮缩放，方向键移动，0 适应"
        aria-label={name}
        onKeyDown={(e) => {
          if (
            e.defaultPrevented ||
            e.nativeEvent.isComposing ||
            e.altKey ||
            e.metaKey ||
            e.ctrlKey ||
            !ready
          )
            return
          if (e.key === 'Escape') {
            e.stopPropagation()
            if (dragging) {
              change(start.current.view)
              drag(false)
            } else if (scale !== 1) change(fit)
            else if (expanded) expandButton.current?.click()
            else e.currentTarget.closest('section')?.querySelector('select')?.focus()
            return
          }
          if (e.key.length === 1 && !single(e.target)) return
          switch (e.key) {
            case '+':
            case '=':
              zoom(1.25)
              break
            case '-':
              zoom(0.8)
              break
            case '0':
              change(fit)
              break
            case 'ArrowLeft':
              change({ ...view, x: x - 0.1 / scale })
              break
            case 'ArrowRight':
              change({ ...view, x: x + 0.1 / scale })
              break
            case 'ArrowUp':
              change({ ...view, y: y - 0.1 / scale })
              break
            case 'ArrowDown':
              change({ ...view, y: y + 0.1 / scale })
              break
            default:
              return
          }
          e.preventDefault()
        }}
      >
        {src && (
          <img
            src={src}
            alt={name}
            draggable={false}
            onLoad={(e) =>
              set({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })
            }
            onError={() => set('error')}
            data-drag={dragging}
            style={{
              visibility: ready ? 'visible' : 'hidden',
              transform:
                'scale(' +
                scale +
                ') translate(' +
                (0.5 - x) * 100 +
                '%, ' +
                (0.5 - y) * 100 +
                '%)',
            }}
            onPointerDown={(e) => {
              root.current?.focus({ preventScroll: true })
              if (e.button !== 0 || scale === 1) return
              e.currentTarget.setPointerCapture(e.pointerId)
              start.current = { x: e.clientX, y: e.clientY, view }
              drag(true)
            }}
            onPointerMove={(e) => {
              if (!dragging || !e.currentTarget.hasPointerCapture(e.pointerId)) return
              const origin = start.current,
                box = e.currentTarget.getBoundingClientRect()
              change({
                scale,
                x: origin.view.x - (e.clientX - origin.x) / box.width,
                y: origin.view.y - (e.clientY - origin.y) / box.height,
              })
            }}
            onLostPointerCapture={() => drag(false)}
            onDoubleClick={() => change(scale === 1 ? { ...fit, scale: 2 } : fit)}
          />
        )}
        {!ready && (
          <span>
            {!src ? empty : loaded === 'error' ? '文件不可用，请重新检查' : '正在载入样张…'}
          </span>
        )}
      </div>
      <div className="row">
        <button
          disabled={!ready || scale === 1}
          aria-label={name + '缩小'}
          onClick={() => zoom(0.8)}
        >
          <ZoomOut />
        </button>
        <button disabled={!ready} title="适应画布 (0)" onClick={() => change(fit)}>
          {Math.round(scale * 100)}%
        </button>
        <button
          disabled={!ready || scale === 12}
          aria-label={name + '放大'}
          onClick={() => zoom(1.25)}
        >
          <ZoomIn />
        </button>
        {ready && (
          <small>
            {loaded.width} × {loaded.height}
          </small>
        )}
        <button ref={expandButton} onClick={(e) => toggle(e.currentTarget)}>
          {expanded ? <Minimize2 /> : <Maximize2 />}
          {expanded ? '收起' : '展开'}
        </button>
      </div>
    </>
  )
}
