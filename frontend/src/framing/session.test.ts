import { it, expect, vi, afterEach } from 'vitest'
import { Session, type Frame, type Selection } from './session'
const frame: Frame = {
  source_id: 's',
  source_version: 'file',
  version: '1',
  width: 100,
  height: 100,
  crops: [],
}
const row = {
  crop_id: 'new',
  ratio: '原比例',
  res: 512,
  box: [0, 0, 1, 1] as [number, number, number, number],
}
afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})
it('serializes edits, saves the latest order and waits for the last acknowledgement before leaving', async () => {
  const writes: RequestInit[] = []
  let finish!: (r: Response) => void
  vi.stubGlobal('fetch', (_: string, init: RequestInit) => {
    writes.push(init)
    return new Promise<Response>((r) => {
      finish = r
    })
  })
  const leave = vi.fn(),
    old = vi.fn(),
    s = new Session('p', frame, undefined, vi.fn(), vi.fn())
  s.edit([row], 'new')
  s.edit([{ ...row, res: 768 }], 'new')
  s.edit([])
  s.leave(old)
  s.leave(leave)
  expect(writes.length).toBe(1)
  const ack = (version: string, crops: unknown[]) =>
    finish(Response.json({ frame: { ...frame, version, crops }, project: { id: 'p', version } }))
  ack('2', [row])
  await vi.waitFor(() => expect(writes.length).toBe(2))
  expect(JSON.parse(String(writes[1].body))).toMatchObject({ version: '2', crops: [] })
  expect(leave).not.toHaveBeenCalled()
  ack('3', [])
  await vi.waitFor(() => expect(leave).toHaveBeenCalledTimes(1))
  expect(old).not.toHaveBeenCalled()
  expect(s.dirty).toBe(false)
})
it.each(['conflict', 'unknown'])(
  'keeps the draft on %s and blocks duplicate sends',
  async (reason) => {
    const fetch = vi.fn(async () => {
      if (reason === 'unknown') throw Error()
      return Response.json({ detail: 'stale_version' }, { status: 409 })
    })
    vi.stubGlobal('fetch', fetch)
    const s = new Session('p', frame, undefined, vi.fn(), vi.fn()),
      leave = vi.fn()
    s.edit([row])
    s.leave(leave)
    await vi.waitFor(() => expect(s.failure).toBe(reason))
    s.flush()
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(s.current.rows).toEqual([row])
    expect(s.dirty).toBe(true)
    expect(leave).not.toHaveBeenCalled()
  },
)
it('coalesces held arrow keys as one undo step', () => {
  vi.useFakeTimers()
  const fetch = vi.fn(() => new Promise(() => {}))
  vi.stubGlobal('fetch', fetch)
  const s = new Session('p', frame, undefined, vi.fn(), vi.fn())
  s.edit([row], 'new', true)
  s.edit([{ ...row, res: 768 }], 'new', true)
  vi.advanceTimersByTime(249)
  expect(fetch).not.toHaveBeenCalled()
  vi.advanceTimersByTime(1)
  expect(fetch).toHaveBeenCalledTimes(1)
  s.undo()
  expect(s.current.rows).toEqual([])
})
it('declining deletion of a reviewed region preserves history and sends no write', () => {
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  const crop = {
    ...row,
    has_results: true,
    excluded: false,
    item_id: 'i',
    crop_version: 'v',
    legacy_full: false,
    vision: [1024, 1024],
    train: [512, 512],
    effective_box: row.box,
  }
  const s = new Session('p', { ...frame, crops: [crop] }, row.crop_id, vi.fn(), vi.fn())
  s.edit([])
  expect(confirm).toHaveBeenCalledTimes(1)
  expect(s.past).toHaveLength(0)
  expect(s.current.rows).toHaveLength(1)
  expect(fetch).not.toHaveBeenCalled()
  confirm.mockRestore()
})
it('keeps the final inset while a translated selection is dirty', () => {
  const base = { ...row, ratio: '1:1', box: [0.2, 0, 0.8, 1] as typeof row.box }
  const crop = {
    ...base,
    has_results: false,
    excluded: false,
    item_id: 'i',
    crop_version: 'v',
    legacy_full: false,
    vision: [1024, 1024],
    train: [512, 512],
    effective_box: [0.2, 0.2, 0.8, 0.8] as typeof row.box,
  }
  const s = new Session('p', { ...frame, crops: [crop] }, row.crop_id, vi.fn(), vi.fn())
  const moved = { x: 25, y: 0, w: 60, h: 100 }
  expect(s.effective(base, moved)).toEqual({ x: 25, y: 20, w: 60, h: 60 })
})
const parent = {
  ...row,
  crop_id: 'B',
  ratio: '1:1',
  has_results: false,
  excluded: true,
  item_id: 'b',
  crop_version: 'v',
  legacy_full: false,
  vision: [1024, 1024],
  train: [512, 512],
  effective_box: row.box,
}
it.each([false, true])(
  'retains copy ancestry through reorder, removed intermediate = %s',
  async (removed) => {
    const s = new Session('p', { ...frame, crops: [parent] }, 'B', vi.fn(), vi.fn())
    const writes: Selection[][] = []
    let ack!: (r: Response) => void
    vi.stubGlobal('fetch', (_: string, init: RequestInit) => {
      writes.push(JSON.parse(String(init.body)).crops)
      return new Promise<Response>((resolve) => {
        ack = resolve
      })
    })
    const first = { ...row, crop_id: '1', from_id: 'B' },
      second = { ...row, crop_id: '2', from_id: '1' },
      third = { ...row, crop_id: '3', from_id: '2' }
    s.edit([parent, first])
    s.edit([parent, first, second])
    s.edit([parent, first, second, third])
    s.edit(removed ? [third, parent, first] : [third, second, parent, first])
    ack(
      Response.json({
        project: { id: 'p', version: '2' },
        frame: { ...frame, version: '2', crops: [parent, first] },
      }),
    )
    await vi.waitFor(() => expect(writes).toHaveLength(2))
    expect(writes[1][0].from_id).toBe(removed ? '1' : '2')
  },
)
it('sends the restored source when copying immediately after undo', async () => {
  const s = new Session('p', { ...frame, crops: [parent] }, 'B', vi.fn(), vi.fn())
  const writes: Selection[][] = []
  vi.stubGlobal('fetch', async (_: string, init: RequestInit) => {
    writes.push(JSON.parse(String(init.body)).crops)
    return Response.json({ project: { id: 'p', version: '2' }, frame: { ...frame, version: '2' } })
  })
  s.edit([])
  s.undo()
  s.edit([{ ...row, from_id: 'B' }, parent])
  await vi.waitFor(() => expect(writes).toHaveLength(2))
  expect(writes[1][0].from_id).toBe('B')
})
it('withholds framing after a size, ratio, or bounds change', () => {
  const s = new Session('p', { ...frame, crops: [parent] }, 'B', vi.fn(), vi.fn())
  const rect = { x: 0, y: 0, w: 100, h: 100 }
  expect(s.effective({ ...parent, res: 768 }, rect)).toBeUndefined()
  expect(s.effective({ ...parent, ratio: '16:9' }, rect)).toBeUndefined()
  expect(s.effective(parent, { ...rect, w: 90 })).toBeUndefined()
})
it('keeps a rejected copy in the draft without falling back to an independent creation', async () => {
  const fetch = vi.fn(async (_path: string, _init: RequestInit) =>
    Response.json({ detail: 'invalid_origin_crop' }, { status: 422 }),
  )
  vi.stubGlobal('fetch', fetch)
  const s = new Session('p', frame, undefined, vi.fn(), vi.fn())
  const orphan = { ...row, from_id: 'missing' }
  s.edit([orphan])
  await vi.waitFor(() => expect(s.failure).toBe('failed'))
  expect(JSON.parse(String(fetch.mock.calls[0][1].body)).crops).toEqual([orphan])
  expect(s.current.rows).toEqual([orphan])
  expect(s.dirty).toBe(true)
})
it('does not publish a receipt for an older size with the same crop ID', async () => {
  vi.stubGlobal('fetch', async () =>
    Response.json({
      frame: { ...frame, version: '2', crops: [parent] },
      project: { id: 'p', version: '2' },
    }),
  )
  const accept = vi.fn()
  const s = new Session('p', { ...frame, crops: [parent] }, 'B', vi.fn(), accept)
  s.edit([{ ...parent, res: 768 }])
  await vi.waitFor(() => expect(s.failure).toBe('unknown'))
  expect(accept).not.toHaveBeenCalled()
  expect(s.dirty).toBe(true)
})
