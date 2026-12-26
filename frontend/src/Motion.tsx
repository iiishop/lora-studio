import { useLayoutEffect, useRef } from 'react'

// Production CSS may shorten 240ms to .24s. Web Animations only takes milliseconds.
export function durationMs(css: CSSStyleDeclaration, token: '--panel' | '--swap') {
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
  return (
    <span className="digits" aria-label={String(n)}>
      {String(n)
        .split('')
        .map((digit, i, all) => (
          <i aria-hidden key={all.length - i + '-' + digit}>
            {digit}
          </i>
        ))}
    </span>
  )
}
