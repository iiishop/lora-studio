import { it, expect, vi, afterEach } from 'vitest'
import { Session, type Frame } from './session'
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
