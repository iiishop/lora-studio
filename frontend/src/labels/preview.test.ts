import { act, renderHook } from '@testing-library/react'
import { afterEach, it, vi, expect } from 'vitest'
import { usePreview } from './usePreview'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
it('withdraws previous prompts, holds IME and ignores late replies across groups', async () => {
  vi.useFakeTimers()
  const pending: ((r: Response) => void)[] = []
  vi.stubGlobal('fetch', () => new Promise<Response>((resolve) => pending.push(resolve)))
  const { result, rerender, unmount } = renderHook(
    ({ group, ime }) => usePreview('/preview', { group }, ime),
    { initialProps: { group: 'A', ime: false } },
  )
  await vi.advanceTimersByTimeAsync(300)
  rerender({ group: 'B', ime: true })
  await vi.advanceTimersByTimeAsync(500)
  expect(pending).toHaveLength(1)
  rerender({ group: 'B', ime: false })
  await vi.advanceTimersByTimeAsync(300)
  await act(async () => pending[1](Response.json('B')))
  await act(async () => pending[0](Response.json('A')))
  expect(result.current.data).toBe('B')
  rerender({ group: 'C', ime: false })
  expect(result.current.data).toBeUndefined()
  unmount()
})
