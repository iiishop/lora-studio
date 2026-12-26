import { useLayoutEffect, useRef } from 'react'

// Production CSS may shorten 240ms to .24s. Web Animations only takes milliseconds.
export function durationMs(css: CSSStyleDeclaration, token: '--panel' | '--swap' | '--fast') {
  const value = css.getPropertyValue(token).trim().toLowerCase()
  const ms = value.endsWith('ms')
    ? Number(value.slice(0, -2))
    : value.endsWith('s')
      ? Number(value.slice(0, -1)) * 1000
      : 0
  return Number.isFinite(ms) && ms > 0 ? ms : 0
}

// Track the indicator, never the text. A second click samples the in-flight position.
export function useIndicator(value: string) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const marker = el.querySelector<HTMLElement>('.marker')!
    const target = el.querySelector<HTMLElement>('[aria-pressed=true],label:has(input:checked)')
    if (!target) {
      marker.hidden = true
      return
    }
    const media = window.matchMedia?.('(prefers-reduced-motion: reduce)')
    function place(move = false) {
      const old = marker.getBoundingClientRect()
      marker.getAnimations?.().forEach((a) => a.cancel())
      marker.hidden = false
      const { offsetWidth: w, offsetHeight: h, offsetLeft: left, offsetTop: top } = target!
      Object.assign(marker.style, {
        left: left + 'px',
        top: top + 'px',
        width: w + 'px',
        height: h + 'px',
      })
      if (
        !move ||
        !w ||
        !h ||
        !old.width ||
        media?.matches ||
        document.body.dataset.keyboard ||
        !marker.animate
      )
        return
      const now = marker.getBoundingClientRect(),
        css = getComputedStyle(marker)
      marker.animate(
        [
          {
            transform:
              'translate(' +
              (old.left - now.left) +
              'px,' +
              (old.top - now.top) +
              'px) scale(' +
              old.width / now.width +
              ',' +
              old.height / now.height +
              ')',
          },
          { transform: 'none' },
        ],
        { duration: durationMs(css, '--swap'), easing: css.getPropertyValue('--move') },
      )
    }
    place(true)
    const reset = () => place()
    const observer =
      window.ResizeObserver &&
      new ResizeObserver(() => {
        if (
          marker.offsetWidth !== target.offsetWidth ||
          marker.offsetLeft !== target.offsetLeft ||
          marker.offsetTop !== target.offsetTop ||
          marker.offsetHeight !== target.offsetHeight
        )
          reset()
      })
    observer?.observe(el)
    observer?.observe(target)
    media?.addEventListener('change', reset)
    return () => {
      observer?.disconnect()
      media?.removeEventListener('change', reset)
    }
  }, [value])
  return ref
}
export function Count({ n }: { n: number }) {
  const root = useRef<HTMLSpanElement>(null)
  const last = useRef<{ n: number; time: number }>({ n, time: -Infinity })
  useLayoutEffect(() => {
    const el = root.current!
    const time = performance.now()
    const prev = last.current
    last.current = { n, time }
    if (n === prev.n || time - prev.time < 180 || document.body.dataset.keyboard || !el.animate)
      return
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    if (media.matches) return
    const css = getComputedStyle(el)
    const digits = String(prev.n).split('').reverse()
    const animations: Animation[] = []
    Array.from(el.children)
      .reverse()
      .forEach((digit, i) => {
        if (digits[i] === digit.textContent || digit.textContent === '.') return
        animations.push(
          digit.animate(
            [
              { transform: 'translateY(' + (n > prev.n ? 100 : -100) + '%)' },
              { transform: 'none' },
            ],
            { duration: durationMs(css, '--swap'), easing: css.getPropertyValue('--out') },
          ),
        )
      })
    const stop = () => animations.forEach((a) => a.cancel())
    media.addEventListener('change', stop)
    return () => {
      stop()
      media.removeEventListener('change', stop)
    }
  }, [n])
  return (
    <span ref={root} className="digits" aria-label={String(n)}>
      {String(n)
        .split('')
        .map((digit, i, all) => (
          <i aria-hidden key={all.length - i}>
            {digit}
          </i>
        ))}
    </span>
  )
}

// Read the moving rectangle before the state change, then animate only the
// compositor transform after layout. Keep child text at its natural scale.
export function movePanel(panel: HTMLElement, from: DOMRect, slideNeighbor = false) {
  const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)')
  if (!panel.animate || document.body.dataset.keyboard || reduce?.matches) return
  const to = panel.getBoundingClientRect()
  if (!to.width || !to.height || !from.width || !from.height) return
  const x = from.width / to.width
  const y = from.height / to.height
  const dx = from.left - to.left
  const dy = from.top - to.top
  if (x === 1 && y === 1 && !dx && !dy) return
  const css = getComputedStyle(panel)
  const duration = durationMs(css, '--panel')
  if (!duration) return
  const options = { duration, easing: css.getPropertyValue('--out').trim() || 'ease-out' }
  const motions = [
    panel.animate(
      [{ transform: `translate(${dx}px, ${dy}px) scale(${x}, ${y})` }, { transform: 'none' }],
      options,
    ),
  ]
  // Sample reciprocal scales along the same eased timeline as the shell.
  const counter = Array.from({ length: 41 }, (_, i) => {
    const t = i / 40
    return { scale: `${1 / (x + (1 - x) * t)} ${1 / (y + (1 - y) * t)}` }
  })
  for (const child of panel.children) motions.push(child.animate(counter, options))
  if (slideNeighbor && panel.nextElementSibling?.matches('.artboard'))
    motions.push(
      panel.nextElementSibling.animate(
        [{ translate: `${from.right - to.right}px` }, { translate: 'none' }],
        options,
      ),
    )
  function stop() {
    for (const motion of motions) motion.cancel()
    window.removeEventListener('resize', stop)
    reduce?.removeEventListener('change', stop)
  }
  motions[0].onfinish = stop
  window.addEventListener('resize', stop)
  reduce?.addEventListener('change', stop)
  return stop
}

export function usePanelChange(value: boolean) {
  const start = useRef<{ panel: HTMLElement; rect: DOMRect } | null>(null)
  useLayoutEffect(() => {
    const previous = start.current
    start.current = null
    if (previous)
      return movePanel(previous.panel, previous.rect, previous.panel.matches('.sources'))
  }, [value])
  return (panel: HTMLElement) => {
    start.current = { panel, rect: panel.getBoundingClientRect() }
  }
}
