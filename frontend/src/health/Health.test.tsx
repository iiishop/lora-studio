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

it.each([
  ['crop', 'stale_version'],
  ['source', 'stale_source'],
  ['crop', 'stale_crop'],
])(
  'binds the entire %s comparison and rescans on %s even after a late response',
  async (kind, conflict) => {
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
      source_id: 's-' + (id === 'c' ? 'b' : id),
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
      targets: items.slice(0, 2).map((x) => ({
        source_id: x.source_id,
        item_id: x.id,
        source_version: 'source-' + x.id,
        crop_id: kind === 'crop' ? x.id : null,
        crop_version: kind === 'crop' ? 'crop-' + x.id : null,
      })),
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
        const targets = issue.targets.map((t) => ({
          ...t,
          source_version: 'new-' + t.item_id,
          crop_version: t.crop_id ? 'new-' + t.item_id : null,
        }))
        return Response.json({
          ...scan,
          version: project.version,
          issues: scans > 2 ? [{ ...issue, targets }] : [issue],
        })
      }
      if (init.method === 'PATCH') {
        writes.push(JSON.parse(String(init.body)))
        if (conflict === 'stale_version') project.version = 'two'
        return Response.json({ detail: conflict }, { status: 409 })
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
    expect(document.activeElement?.textContent).toBe('并排对比')
    if (kind === 'source') {
      expect(screen.getByText(/框 2/)).toBeTruthy()
      expect(screen.getAllByRole('checkbox')).toHaveLength(3)
    }
    fireEvent.click(screen.getByLabelText('排除第 2 项'))
    expect(
      screen.getByText(new RegExp('将排除 1 项，保留 ' + (kind === 'source' ? 2 : 1) + ' 项')),
    ).toBeTruthy()
    const commit = screen.getByText('从项目排除 1 项')
    act(() => {
      commit.click()
      commit.click()
    })
    await screen.findByText(
      conflict === 'stale_version' ? /项目已更新，请重新核对/ : /对比素材已变化/,
    )
    expect(writes).toEqual([
      { version: 'one', items: [{ id: 'b', excluded: true }], comparison: issue.targets },
    ])
    fireEvent.click(await screen.findByText(/并排对比/))
    expect(scans).toBe(3)
    expect(screen.getByAltText('预览 1').getAttribute('src')).toContain('new-a')
    expect((screen.getByLabelText('排除第 2 项') as HTMLInputElement).checked).toBe(false)
  },
)
