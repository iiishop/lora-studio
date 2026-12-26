import { it, expect, vi, afterEach } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { Workbench } from '../Workbench'
import type { Selection } from './session'
afterEach(() => {
  cleanup()
  delete window.pywebview
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})
async function setup(legacy = false) {
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
    configurable: true,
    value: () => Promise.resolve(),
  })
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      disconnect() {}
    },
  )
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener() {},
    removeEventListener() {},
  }))
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) {
      this.open = true
    },
    close(this: HTMLDialogElement) {
      this.open = false
    },
  })
  const confirm_close = vi.fn(async () => {}),
    enable_close_guard = vi.fn(async () => {})
  window.pywebview = { api: { confirm_close, enable_close_guard } }
  const items = ['a', 'b'].map((id) => ({
    id,
    source_id: id,
    filename: 'same.png',
    parts: [],
    prefix: 'hero',
    crop_id: legacy ? id : null,
    legacy_full: legacy,
  }))
  const p = { name: 'demo', id: 'p', version: '1', items, trigger: 'hero' }
  let resolve!: (response: Response) => void, first!: (response: Response) => void
  const writes: { version: string; crops: Selection[]; legacy_action?: string }[] = []
  const frame = {
    source_id: 'a',
    version: '1',
    source_version: 'file',
    width: 100,
    height: 100,
    crops: legacy
      ? [
          {
            crop_id: 'a',
            legacy_full: true,
            box: [0, 0, 1, 1],
            effective_box: [0, 0, 1, 1],
            vision: [1024, 1024],
            train: [512, 512],
            ratio: '原比例',
            res: 512,
          },
        ]
      : [],
  }
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    if (init.method === 'PUT') {
      writes.push(JSON.parse(String(init.body)))
      return new Promise<Response>((done) => {
        resolve = done
      })
    }
    if (path.endsWith('/sources/b'))
      return new Promise<Response>((done) => {
        first = done
      })
    return Response.json(
      path.endsWith('projects') ? { items: [p] } : path.endsWith('/p') ? p : frame,
    )
  })
  render(<Workbench tasks={[]} models={[]} />)
  fireEvent.click(await screen.findByText('demo'))
  fireEvent.click(await screen.findByText('去裁切'))
  await screen.findByRole('application')
  return {
    writes,
    confirm_close,
    enable_close_guard,
    late: () => first(Response.json({ ...frame, source_id: 'b', width: 400 })),
    ack: () =>
      resolve(
        Response.json({
          project: { ...p, version: '2' },
          frame: {
            ...frame,
            version: '2',
            crops: writes[0].crops.map((r) => ({
              ...r,
              effective_box: r.box,
              vision: [1024, 1024],
              train: [512, 512],
            })),
          },
        }),
      ),
  }
}
it('guards browser and desktop close until the authoritative receipt', async () => {
  const { writes, ack, confirm_close, enable_close_guard } = await setup()
  fireEvent.click(screen.getByText('使用整图'))
  const event = new Event('beforeunload', { cancelable: true })
  window.dispatchEvent(event)
  expect(event.defaultPrevented).toBe(true)
  window.dispatchEvent(new Event('studio-close-request'))
  window.dispatchEvent(new Event('studio-close-request'))
  expect(enable_close_guard).toHaveBeenCalled()
  expect(confirm_close).not.toHaveBeenCalled()
  expect(writes).toHaveLength(1)
  await act(async () => ack())
  expect(confirm_close).toHaveBeenCalledTimes(1)
})
it.each(['替换整图', '保留并新增'])(
  'requires explicit %s on legacy full records',
  async (action) => {
    const { writes } = await setup(true)
    fireEvent.click(screen.getByLabelText('复制选区'))
    expect(writes).toHaveLength(0)
    fireEvent.click(screen.getByText(action))
    expect(writes[0].legacy_action).toBe(action === '替换整图' ? 'replace' : 'keep')
    expect(writes[0].crops).toHaveLength(action === '替换整图' ? 1 : 2)
  },
)
it('ignores late frame reads after switching between same-named sources', async () => {
  const { late } = await setup()
  const buttons = screen.getAllByRole('button', { name: /same.png/ })
  fireEvent.click(buttons[1])
  fireEvent.click(buttons[0])
  await screen.findByRole('application')
  await act(async () => late())
  expect(screen.getByAltText('校正后的原图').getAttribute('src')).toContain('/sources/a/')
})
it('keeps the window open and the draft visible on an unconfirmed desktop save', async () => {
  const { confirm_close, writes } = await setup()
  vi.stubGlobal('fetch', async () => {
    throw Error()
  })
  await act(async () => {
    fireEvent.click(screen.getByText('使用整图'))
    window.dispatchEvent(new Event('studio-close-request'))
  })
  expect(await screen.findByText('尚未确认是否保存')).toBeTruthy()
  expect(screen.getByText(/本地草稿/)).toBeTruthy()
  expect(confirm_close).not.toHaveBeenCalled()
  expect(writes.length).toBe(0)
})
it('isolates the editor while waiting to switch sources', async () => {
  const { ack, writes } = await setup(true)
  fireEvent.change(screen.getByLabelText('目标尺寸'), { target: { value: '768' } })
  fireEvent.click(screen.getAllByRole('button', { name: /same.png/ })[1])
  fireEvent.click(screen.getByText('输入坐标'))
  expect(screen.queryByText('应用坐标')).toBeNull()
  fireEvent.click(screen.getByLabelText('复制选区'))
  expect(screen.queryByText('保留并新增')).toBeNull()
  await act(async () => ack())
  expect(writes.length).toBe(1)
  expect(screen.getByText('正在读取原图…')).toBeTruthy()
})
it('keeps training target in the enlarged preview', async () => {
  await setup(true)
  fireEvent.change(screen.getByLabelText('输出目标'), { target: { value: 'train' } })
  fireEvent.load(screen.getByAltText('打标裁切预览'))
  fireEvent.click(screen.getByLabelText('放大裁切预览'))
  expect(screen.getByRole('dialog').getAttribute('aria-label')).toBe('训练输出')
})
it('withdraws the unverified preview and bright border until the matching receipt', async () => {
  const { ack } = await setup(true)
  fireEvent.load(screen.getByAltText('校正后的原图'))
  fireEvent.change(screen.getByLabelText('目标尺寸'), { target: { value: '768' } })
  expect(screen.queryByText('待保存后核对取景')).toBeTruthy()
  expect(document.querySelector('.region.active,.crop-preview svg,.crop-preview img')).toBeNull()
  await act(async () => ack())
  expect(document.querySelector('.region.active')).toBeTruthy()
})
