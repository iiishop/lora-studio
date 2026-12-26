import { useState, useRef, useLayoutEffect, type PointerEvent, type RefObject } from 'react'
import { Hand, MousePointer2, Scan, Minus, Plus, Undo2, Redo2, Maximize } from 'lucide-react'
import { single } from '../Shortcuts'
import { durationMs } from '../Motion'
import {
  adjust,
  fit,
  constrain,
  normalize,
  pixels,
  zoom,
  type Camera,
  type Rect,
  type Size,
} from './geometry'
import { ratios, type Session, type Selection } from './session'
export type DraftRect = Rect & { fresh: boolean }
type Gesture = {
  id: number
  edge: string
  x: number
  y: number
  cam: Camera
  box: Rect
  row?: Selection
}
export type Memory = { cam?: Camera; viewport?: Size; active?: string }
export const number = (i: number) => String(i + 1).padStart(2, '0')
const edges = ['n', 's', 'e', 'w', 'nw', 'ne', 'sw', 'se']
export function Canvas({
  s,
  url,
  filename,
  caption,
  memory,
  add,
  update,
  draft,
  effective,
  show,
  remove,
  page,
  focus,
  retry,
  back,
  coordinates,
  inspect,
  ratio,
  setRatio,
}: {
  s: Session
  filename: string
  caption: string
  url: string
  memory: Memory
  add: (box: Rect) => void
  update: (r: Selection, delay?: boolean) => void
  draft?: DraftRect
  effective?: Rect
  show: (r?: DraftRect) => void
  remove: () => void
  page: (n: number) => void
  focus: RefObject<((r: Selection, smooth?: boolean) => void) | null>
  retry: () => void
  back: () => void
  coordinates: () => void
  inspect: () => void
  ratio: string
  setRatio: (v: string) => void
}) {
  const { width: w, height: h } = s.frame,
    image = { w, h }
  const { active, rows } = s.current,
    current = rows.find((r) => r.crop_id === active)
  const [tool, choose] = useState('select'),
    [held, hold] = useState(false),
    [ready, loaded] = useState<boolean>()
  const el = useRef<HTMLDivElement>(null),
    drag = useRef<Gesture | null>(null),
    previous = useRef<Camera | null>(null)
  const viewport = useRef<Size>({ w: 1, h: 1 }),
    animation = useRef(0)
  const [cam, paint] = useState<Camera>(memory.cam ?? { x: 0, y: 0, k: 1 })
  const layer = useRef<HTMLDivElement>(null)
  const rendered = useRef(cam)
  const pointerFrame = useRef(0)
  // Transform the already positioned artwork until the camera settles. Keep
  // hit targets and labels at screen scale, including when zoom is interrupted.
  function clearTransform() {
    if (!layer.current) return
    layer.current.style.transform = ''
    layer.current.style.removeProperty('--inverse')
  }
  useLayoutEffect(() => {
    rendered.current = cam
    clearTransform()
  }, [cam])
  function draw(c: Camera) {
    const base = rendered.current
    const k = c.k / base.k
    memory.cam = c
    const node = layer.current
    if (!node) return
    node.style.transform =
      'translate(' + (c.x - k * base.x) + 'px,' + (c.y - k * base.y) + 'px) scale(' + k + ')'
    node.style.setProperty('--inverse', String(1 / k))
  }
  function move(c: Camera, animate = false) {
    cancelAnimationFrame(animation.current)
    const start = memory.cam,
      reduce = matchMedia('(prefers-reduced-motion: reduce)')
    function apply(next: Camera) {
      memory.cam = next
      paint(next)
    }
    if (!animate || !start || reduce.matches || document.body.dataset.keyboard) {
      apply(c)
      return
    }
    const duration = durationMs(getComputedStyle(el.current!), '--panel')
    const time = performance.now()
    function tick(t: number) {
      const f =
        reduce.matches || !duration
          ? 1
          : 1 - Math.pow(1 - Math.min(1, Math.max(0, t - time) / duration), 4)
      if (f === 1) {
        apply(c)
        return
      }
      draw({
        x: start!.x + (c.x - start!.x) * f,
        y: start!.y + (c.y - start!.y) * f,
        k: start!.k + (c.k - start!.k) * f,
      })
      if (f < 1) animation.current = requestAnimationFrame(tick)
    }
    animation.current = requestAnimationFrame(tick)
  }
  function center(rect: Rect = { x: 0, y: 0, w, h }, smooth = false) {
    const v = viewport.current,
      k = Math.min(Math.max(fit(image, v), 8), fit(rect, v))
    move(
      { k, x: v.w / 2 - (rect.x + rect.w / 2) * k, y: v.h / 2 - (rect.y + rect.h / 2) * k },
      smooth,
    )
  }
  function fitView(smooth = false) {
    center(undefined, smooth)
    el.current?.scrollIntoView?.({ block: 'nearest' })
  }
  function magnify(f: number) {
    const v = viewport.current
    move(zoom(cam, v.w / 2, v.h / 2, f, image, v))
  }
  function cancel() {
    cancelAnimationFrame(pointerFrame.current)
    if (drag.current?.edge === 'pan') move({ ...drag.current.cam })
    drag.current = null
    show(undefined)
    hold(false)
  }
  useLayoutEffect(() => {
    focus.current = (r, smooth = false) => {
      previous.current = memory.cam ?? null
      center(pixels(r.box, image), smooth)
      el.current?.focus()
    }
    const node = el.current!
    function resize() {
      const v = { w: node.clientWidth, h: node.clientHeight }
      if (!v.w || !v.h) return
      if (drag.current) cancel()
      const last = memory.viewport,
        c = memory.cam
      viewport.current = memory.viewport = v
      if (!c || !last || c.k === fit(image, last)) center()
      else
        move(
          constrain({ k: c.k, x: c.x + (v.w - last.w) / 2, y: c.y + (v.h - last.h) / 2 }, image, v),
        )
    }
    const obs = new ResizeObserver(resize)
    obs.observe(node)
    resize()
    function wheel(e: WheelEvent) {
      if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return
      e.preventDefault()
      const c = memory.cam
      if (!c || drag.current) return
      const bounds = node.getBoundingClientRect()
      move(
        zoom(
          c,
          e.clientX - bounds.left,
          e.clientY - bounds.top,
          c.k * Math.pow(1.1, -e.deltaY / (e.deltaMode ? 3 : 100)),
          image,
          viewport.current,
        ),
      )
    }
    node.addEventListener('wheel', wheel, { passive: false })
    window.addEventListener('blur', cancel)
    return () => {
      obs.disconnect()
      node.removeEventListener('wheel', wheel)
      window.removeEventListener('blur', cancel)
      cancelAnimationFrame(animation.current)
      cancelAnimationFrame(pointerFrame.current)
      focus.current = null
    }
  }, [memory])
  function start(e: PointerEvent<HTMLDivElement>) {
    if (!ready || drag.current || e.button > 1 || !e.isPrimary) return
    e.preventDefault()
    cancelAnimationFrame(animation.current)
    const cam = memory.cam ?? rendered.current
    paint({ ...cam })
    const node = e.currentTarget
    node.focus()
    const target = (e.target as HTMLElement).closest<HTMLElement>('[data-crop]')
    const row = rows.find((r) => r.crop_id === target?.dataset.crop)
    const edge =
      e.button === 1 || held || tool === 'pan'
        ? 'pan'
        : tool === 'new' || !row
          ? 'new'
          : (e.target as HTMLElement).dataset.edge || 'move'
    const b = node.getBoundingClientRect()
    const x = Math.round((e.clientX - b.left - cam.x) / cam.k),
      y = Math.round((e.clientY - b.top - cam.y) / cam.k)
    if (edge === 'new' && (x < 0 || y < 0 || x > w || y > h)) return
    if (row && edge !== 'new' && edge !== 'pan') s.select(row.crop_id)
    node.setPointerCapture(e.pointerId)
    drag.current = {
      id: e.pointerId,
      edge,
      x: e.clientX,
      y: e.clientY,
      cam,
      row,
      box:
        edge === 'new' || !row
          ? { x, y, w: 0, h: 0 }
          : edge === 'move'
            ? pixels(row.box, image)
            : (s.effective(row, pixels(row.box, image)) ?? pixels(row.box, image)),
    }
  }
  function track(e: PointerEvent, end = false) {
    const d = drag.current
    if (!d || d.id !== e.pointerId) return
    if (end) drag.current = null
    const dx = e.clientX - d.x,
      dy = e.clientY - d.y
    if (d.edge === 'pan') {
      const next = constrain(
        { ...d.cam, x: d.cam.x + dx, y: d.cam.y + dy },
        image,
        viewport.current,
      )
      if (end) move(next)
      else draw(next)
      return
    }
    const [a, b] = (d.edge === 'new' ? ratio : d.row!.ratio).split(':').map(Number)
    const rect = adjust(
      d.box,
      d.edge,
      Math.round(dx / d.cam.k),
      Math.round(dy / d.cam.k),
      image,
      a / b,
    )
    if (!end) {
      show(rect.w && rect.h ? { ...rect, fresh: d.edge === 'new' } : undefined)
      return
    }
    show(undefined)
    if (!rect.w || !rect.h || (!dx && !dy)) return
    if (d.edge === 'new') {
      add(rect)
      choose('select')
    } else if (
      d.row &&
      Object.keys(rect).some((key) => rect[key as keyof Rect] !== d.box[key as keyof Rect])
    )
      update({ ...d.row, box: normalize(rect, image) })
  }
  const position = (r: Rect) => ({
    left: cam.x + r.x * cam.k,
    top: cam.y + r.y * cam.k,
    width: r.w * cam.k,
    height: r.h * cam.k,
  })
  function button(
    label: string,
    icon: React.ReactNode,
    action: () => void,
    pressed?: boolean,
    disabled = false,
  ) {
    return (
      <button
        aria-label={label}
        title={label}
        disabled={disabled}
        aria-pressed={pressed}
        onClick={() => {
          action()
          el.current?.focus()
        }}
      >
        {icon}
      </button>
    )
  }
  return (
    <section className="artboard" inert={s.leaving}>
      <div className="tools">
        {button(
          '新建选区 N',
          <>
            <Scan />
            <span>新建</span>
          </>,
          () => choose('new'),
          tool === 'new',
        )}
        {button('选择', <MousePointer2 />, () => choose('select'), tool === 'select')}
        {button('平移 · 空格拖动', <Hand />, () => choose('pan'), tool === 'pan' || held)}
        <select
          aria-label="新建选区比例"
          title="新建选区比例"
          value={ratio}
          onChange={(e) => setRatio(e.target.value)}
        >
          {ratios.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
        {button('缩小', <Minus />, () => magnify(cam.k / 1.1))}
        <output>{Math.round(cam.k * 100)}%</output>
        {button('放大', <Plus />, () => magnify(cam.k * 1.1))}
        {button(
          '适应窗口 F',
          <>
            <Maximize />
            <span>适应</span>
          </>,
          () => fitView(true),
        )}
        {button('原始大小 1', '1:1', () => magnify(1))}
        {button('撤销 Ctrl+Z', <Undo2 />, () => s.undo(), undefined, !s.past.length)}
        {button('重做 Ctrl+Shift+Z', <Redo2 />, () => s.undo(true), undefined, !s.future.length)}
      </div>
      <div
        ref={el}
        tabIndex={0}
        role="application"
        aria-label="裁切画布"
        className="viewport"
        data-tool={held ? 'pan' : tool}
        onPointerDown={start}
        onPointerMove={(e) => {
          if (!drag.current) return
          cancelAnimationFrame(pointerFrame.current)
          pointerFrame.current = requestAnimationFrame(() => track(e))
        }}
        onPointerUp={(e) => track(e, true)}
        onLostPointerCapture={() => {
          if (drag.current) cancel()
        }}
        onPointerCancel={cancel}
        onBlur={cancel}
        onDoubleClick={(e) => {
          if (current && (e.target as HTMLElement).closest('[data-crop]'))
            focus.current?.(current, true)
        }}
        onKeyUp={(e) => {
          if (e.key === ' ') hold(false)
        }}
        onKeyDown={(e) => {
          if (e.nativeEvent.isComposing || e.altKey) return
          const key = e.key.toLowerCase()
          if (key.length === 1 && key !== ' ' && !single(e.target)) return
          if (key === 'escape') {
            e.preventDefault()
            if (drag.current) cancel()
            else if (previous.current) {
              move(previous.current)
              previous.current = null
            } else choose('select')
            return
          }
          if (drag.current) {
            e.preventDefault()
            return
          }
          if (e.ctrlKey || e.metaKey) return
          const step = e.shiftKey ? 10 : 1
          if (key === ' ') hold(true)
          else if (key === 'n') choose('new')
          else if (key === 'f' || key === '0') fitView()
          else if (key === '1') magnify(1)
          else if (key === '+' || key === '=') magnify(cam.k * 1.1)
          else if (key === '-') magnify(cam.k / 1.1)
          else if (key === 'pageup' || key === 'pagedown') page(key === 'pageup' ? -1 : 1)
          else if (current && key === 'enter') focus.current?.(current)
          else if (current && key === 'delete' && !e.repeat) remove()
          else if (current && key.startsWith('arrow')) {
            const original = pixels(current.box, image)
            const rect = adjust(
              original,
              'move',
              key === 'arrowleft' ? -step : key === 'arrowright' ? step : 0,
              key === 'arrowup' ? -step : key === 'arrowdown' ? step : 0,
              image,
            )
            if (original.x !== rect.x || original.y !== rect.y)
              update({ ...current, box: normalize(rect, image) }, true)
          } else return
          e.preventDefault()
        }}
      >
        {ready === false ? (
          <div className="row">
            原图读取失败<button onClick={retry}>重试</button>
            <button onClick={back}>回素材核对</button>
          </div>
        ) : (
          <div ref={layer} className="art-layer">
            <img
              draggable={false}
              src={url}
              alt="校正后的原图"
              style={position({ x: 0, y: 0, w, h })}
              onLoad={() => loaded(true)}
              onError={() => loaded(false)}
            />
            {ready &&
              rows.map((r, i) => {
                const selected = !draft?.fresh && r.crop_id === active
                const moving = selected && !!draft
                const outer = moving ? draft : pixels(r.box, image)
                const actual = selected ? effective : s.effective(r, outer)
                if (!actual)
                  return (
                    <div
                      key={r.crop_id}
                      className="region outer-box"
                      data-crop={r.crop_id}
                      style={position(outer)}
                    >
                      <span>{number(i)}</span>
                    </div>
                  )
                const inset = actual.w !== outer.w || actual.h !== outer.h
                return (
                  <div key={r.crop_id}>
                    {inset && <div className="outer-box" style={position(outer)} />}
                    <div
                      className={'region' + (selected ? ' active' : '') + (moving ? ' moving' : '')}
                      data-crop={r.crop_id}
                      style={position(actual)}
                    >
                      <span>
                        {number(i)}
                        {inset && selected ? ' · 实际取景' : ''}
                      </span>
                      {selected &&
                        edges.map((edge) => (
                          <i
                            key={edge}
                            data-edge={edge}
                            className={edge}
                            style={{ cursor: edge + '-resize' }}
                          />
                        ))}
                    </div>
                  </div>
                )
              })}
            {draft?.fresh && (
              <div
                className={effective ? 'region active moving' : 'region outer-box'}
                style={position(draft)}
              >
                <span>{number(rows.length)} · 草稿</span>
              </div>
            )}
          </div>
        )}
      </div>
      <div className="canvas-foot">
        <small className="frame-name" title={filename}>
          {filename}
        </small>
        <small>{caption} · J / K</small>
        {draft ? (
          <b>
            {draft.w} × {draft.h} px
          </b>
        ) : !rows.length ? (
          <span>拖出一个选区，或使用整图</span>
        ) : (
          <small>{tool === 'new' ? '拖动新建选区' : w + ' × ' + h + '　滚轮缩放 · 空格平移'}</small>
        )}
        <button onClick={coordinates}>输入坐标</button>
        <button className="open-inspector" onClick={inspect}>
          选区详情
        </button>
      </div>
    </section>
  )
}
