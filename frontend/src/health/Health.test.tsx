import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, it, vi, expect } from 'vitest'
import { Advisor } from './Hardware'
import { Workbench } from '../Workbench'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

it('drops delayed assessments for previously selected models', async () => {
  const queued: ((r: Response) => void)[] = []
  vi.stubGlobal('fetch', () => new Promise<Response>((done) => queued.push(done)))
  const view = render(<Advisor model={{ id: 'a', name: 'first' }} />)
  await waitFor(() => expect(queued).toHaveLength(1))
  view.rerender(<Advisor model={{ id: 'b', name: 'second' }} />)
  await waitFor(() => expect(queued).toHaveLength(2))
  const reply = (level: string) =>
    Response.json({ level, required_mib: 8192, patch: {}, reasons: [] })
  await act(async () => queued[1](reply('error')))
  await act(async () => queued[0](reply('ok')))
  expect(screen.getByText(/不推荐训练/)).toBeTruthy()
})

it('discards late scans and requires a new selection after a conflicting exclusion', async () => {
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) {
      this.open = true
    },
    close(this: HTMLDialogElement) {
      this.open = false
    },
  })
  const items = ['a', 'b', 'c'].map((id) => ({
    id,
    source_id: 's',
    crop_id: id,
    filename: 'same.jpg',
    parts: [],
    excluded: false,
    word: '',
    prefix: '',
    group_word: '',
  }))
  const project = { id: 'demo', trigger: 'test', name: '合成项目', items, version: 'one' }
  const issue = {
    code: 'duplicate',
    level: 'warning',
    message: '重复',
    similarity: 1,
    targets: items.slice(0, 2).map((x) => ({ ...x, item_id: x.id, crop_version: 'v' })),
  }
  const scan = {
    version: 'one',
    summary: { errors: 0, warnings: 1, passed: 2 },
    issues: [issue],
    groups: [],
    tags: [],
  }
  const writes: unknown[] = []
  let resolve!: (r: Response) => void
  let scans = 0
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    if (path.endsWith('/diagnostics')) {
      if (++scans === 1) return new Promise<Response>((done) => (resolve = done))
      return Response.json({ ...scan, version: project.version })
    }
    if (init.method === 'PATCH') {
      writes.push(JSON.parse(String(init.body)))
      project.version = 'two'
      return Response.json({ detail: 'stale_version' }, { status: 409 })
    }
    return Response.json(path.endsWith('/demo') ? project : { items: [project] })
  })
  render(<Workbench tasks={[]} models={[]} />)
  fireEvent.click(await screen.findByText('合成项目'))
  fireEvent.click(await screen.findByRole('button', { name: '数据集体检' }))
  fireEvent.click(screen.getByText('刷新体检'))
  await screen.findByText(/并排对比/)
  await act(async () => resolve(Response.json({ ...scan, issues: [] })))
  fireEvent.click(screen.getByText(/并排对比/))
  fireEvent.click(screen.getByLabelText('排除第 2 项'))
  const commit = screen.getByText('从项目排除 1 项')
  act(() => {
    commit.click()
    commit.click()
  })
  await screen.findByText(/项目已更新，请重新核对/)
  expect(writes).toEqual([{ version: 'one', items: [{ id: 'b', excluded: true }] }])
  fireEvent.click(await screen.findByText(/并排对比/))
  expect((screen.getByLabelText('排除第 2 项') as HTMLInputElement).checked).toBe(false)
})
