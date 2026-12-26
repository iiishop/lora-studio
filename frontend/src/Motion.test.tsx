import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { useIndicator } from './Motion'
import { Workbench } from './Workbench'

function Options({ selected, duration }: { selected: string; duration: string }) {
  const ref = useIndicator(selected)
  return (
    <div ref={ref}>
      <i className="marker" style={{ '--swap': duration } as React.CSSProperties} />
      <button aria-pressed={selected === 'first'}>first</button>
      <button aria-pressed={selected === 'second'}>second</button>
    </div>
  )
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it.each([
  ['240ms', '180ms'],
  ['.24s', '.18s'],
  [' 240ms ', ' 0.18s '],
])('passes milliseconds to the rail and selection marker for %s and %s', async (panel, swap) => {
  vi.stubGlobal('fetch', async () => Response.json({ items: [] }))
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  const animate = vi.fn(() => ({}))
  const shell = render(<Workbench tasks={[]} models={[]} />)
  await screen.findByText(/还没有项目/)
  const main = screen.getByRole('main')
  main.style.setProperty('--panel', panel)
  Object.assign(main.firstElementChild!, { animate, getAnimations: () => [] })
  fireEvent.click(screen.getByRole('button', { name: '切换阶段栏' }))
  expect(animate).toHaveBeenCalledWith(expect.any(Array), expect.objectContaining({ duration: 240 }))
  shell.unmount()
  animate.mockClear()

  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(64)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(32)
  const { rerender, container } = render(<Options selected="first" duration={swap} />)
  const marker = container.querySelector('.marker')!
  Object.assign(marker, { animate })
  vi.spyOn(marker, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 64, 32))
  rerender(<Options selected="second" duration={swap} />)
  expect(animate).toHaveBeenCalledWith(expect.any(Array), expect.objectContaining({ duration: 180 }))
})
