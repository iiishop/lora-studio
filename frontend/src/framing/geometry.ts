export type Size = { w: number; h: number }
export type Rect = Size & { x: number; y: number }
export type Camera = { x: number; y: number; k: number }
export type Box = [number, number, number, number]
export function pixels([l, t, r, b]: Box, { w, h }: Size): Rect {
  const x = Math.round(l * w),
    y = Math.round(t * h)
  return { x, y, w: Math.round(r * w) - x, h: Math.round(b * h) - y }
}
export const normalize = ({ x, y, w, h }: Rect, image: Size): Box => [
  x / image.w,
  y / image.h,
  (x + w) / image.w,
  (y + h) / image.h,
]
export const clamp = (v: number, min: number, max: number) => Math.min(max, Math.max(v, min))
export function adjust(
  b: Rect,
  edge: string,
  dx: number,
  dy: number,
  image: Size,
  ratio = 0,
): Rect {
  if (edge === 'move')
    return { ...b, x: clamp(b.x + dx, 0, image.w - b.w), y: clamp(b.y + dy, 0, image.h - b.h) }
  const fresh = edge === 'new'
  const sx = fresh ? Math.sign(dx) || 1 : edge.includes('w') ? -1 : edge.includes('e') ? 1 : 0
  const sy = fresh ? Math.sign(dy) || 1 : edge.includes('n') ? -1 : edge.includes('s') ? 1 : 0
  const ax = b.x + (sx < 0 && !fresh ? b.w : 0),
    ay = b.y + (sy < 0 && !fresh ? b.h : 0)
  const maxW = sx < 0 ? ax : image.w - ax,
    maxH = sy < 0 ? ay : image.h - ay
  let w = clamp((fresh ? 0 : b.w) + sx * dx, 0, maxW),
    h = clamp((fresh ? 0 : b.h) + sy * dy, 0, maxH)
  if (ratio) {
    const length = Math.min(maxW, maxH * ratio, !sx ? h * ratio : !sy ? w : Math.max(w, h * ratio))
    w = Math.round(length)
    h = Math.round(length / ratio)
  }
  return { x: sx < 0 ? ax - w : ax, y: sy < 0 ? ay - h : ay, w, h }
}
export function fit(image: Size, viewport: Size) {
  return Math.min(viewport.w / image.w, viewport.h / image.h)
}
export function constrain(c: Camera, image: Size, v: Size) {
  const w = image.w * c.k,
    h = image.h * c.k
  return {
    ...c,
    x: clamp(c.x, Math.min(32, w) - w, v.w - Math.min(32, w)),
    y: clamp(c.y, Math.min(32, h) - h, v.h - Math.min(32, h)),
  }
}
export function zoom(c: Camera, x: number, y: number, target: number, image: Size, v: Size) {
  const base = fit(image, v),
    k = clamp(target, Math.min(0.1, base), Math.max(8, base))
  return constrain({ x: x - ((x - c.x) * k) / c.k, y: y - ((y - c.y) * k) / c.k, k }, image, v)
}
