import { expect, it } from 'vitest'
import { adjust, zoom } from './geometry'
const image = { w: 800, h: 600 },
  box = { x: 100, y: 100, w: 200, h: 100 }
it('clamps moves, reverse creation and ratio-locked handles in oriented pixels', () => {
  expect(adjust(box, 'move', 900, -300, image)).toEqual({ ...box, x: 600, y: 0 })
  expect(adjust(box, 'new', -200, 600, image)).toEqual({ x: 0, y: 100, w: 100, h: 500 })
  expect(adjust(box, 'nw', -150, -20, image, 2)).toEqual({ x: 0, y: 50, w: 300, h: 150 })
  expect(adjust(box, 'e', -200, 10, image).w).toBe(0)
})
it('keeps the point beneath the cursor fixed across zoom', () => {
  expect(zoom({ x: 10, y: 50, k: 0.5 }, 110, 150, 1, image, image)).toEqual({
    x: -90,
    y: -50,
    k: 1,
  })
})
