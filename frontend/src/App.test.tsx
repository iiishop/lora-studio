import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import App from './App'

const responses: Record<string, unknown> = {
  '/api/health': { status: 'ok', version: 2 },
  '/api/registry/models': { items: [{ id: 'demo', name: '合成模型', extra: true }] },
  '/api/registry/task-types': { items: [{ id: 'sample', name: '示例类型' }] },
}

async function success(path: string) {
  return Response.json(path === '/api/projects' ? { items: [] } : responses[path])
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

it('withholds partial results on HTTP failure and reloads all endpoints on retry', async () => {
  const request = vi
    .fn(success)
    .mockImplementationOnce(success)
    .mockResolvedValueOnce(new Response('private detail', { status: 503 }))
  vi.stubGlobal('fetch', request)
  render(<App />)
  const retry = await screen.findByRole('button', { name: '重试' })
  expect(screen.queryByText('示例类型')).toBeNull()
  expect(screen.queryByText(/private detail/)).toBeNull()
  fireEvent.click(retry)
  expect(screen.queryByRole('button')).toBeNull()
  expect(await screen.findByText('合成模型')).toBeTruthy()
  expect(screen.getByText('示例类型')).toBeTruthy()
  expect(await screen.findByText(/还没有项目/)).toBeTruthy()
  await waitFor(() => expect(request).toHaveBeenCalledTimes(8))
  expect(request.mock.calls.map(([path]) => path)).toEqual([
    ...Object.keys(responses),
    ...Object.keys(responses),
    '/api/projects',
    '/api/hardware/profile',
  ])
})

it.each([
  ['/api/health', { status: 'down' }],
  ['/api/registry/models', { items: [{ id: 'missing-name' }] }],
  ['/api/registry/task-types', { items: null }],
] as const)('rejects malformed or unhealthy %s', async (endpoint, body) => {
  vi.stubGlobal('fetch', (path: string) =>
    path === endpoint ? Response.json(body) : success(path),
  )
  render(<App />)
  expect(await screen.findByRole('button', { name: '重试' })).toBeTruthy()
  expect(screen.queryByText('本地服务已连接')).toBeNull()
})

it('aborts a stalled check and ignores its late result after recovery', async () => {
  vi.useFakeTimers()
  let finish!: (response: Response) => void
  let firstSignal!: AbortSignal
  vi.stubGlobal(
    'fetch',
    vi
      .fn((path: string, _options: RequestInit) => success(path))
      .mockImplementationOnce((_, options) => {
        firstSignal = options.signal!
        return new Promise<Response>((resolve) => {
          finish = resolve
        })
      }),
  )
  render(<App />)
  await act(() => vi.advanceTimersByTimeAsync(10_000))
  expect(firstSignal.aborted).toBe(true)
  vi.useRealTimers()
  fireEvent.click(screen.getByRole('button', { name: '重试' }))
  await screen.findByText('本地服务已连接')
  await act(async () => {
    finish(Response.json({ status: 'down' }))
  })
  expect(screen.getByText('本地服务已连接')).toBeTruthy()
})

it('disambiguates duplicate model names everywhere by registration ID', async () => {
  vi.stubGlobal('fetch', async (path: string) =>
    path === '/api/registry/models'
      ? Response.json({ items: ['xl', 'ink-xl'].map((id) => ({ id, name: 'XL' })) })
      : success(path),
  )
  render(<App />)
  expect(await screen.findByText('XL · ink-xl')).toBeTruthy()
  expect(screen.getByText('XL · xl')).toBeTruthy()
})
