import { afterEach, expect, it, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, act } from '@testing-library/react'
import App from './App'
const row = {
  filename: 'same.png',
  region: [1, 2, 3, 4],
  shared: false,
  excluded: false,
  source_group: 'coat',
  group_id: 'g',
  group_word: 'sky',
  parts: [],
  word: 'sky',
  prefix: 'j, sky',
}
const project = {
  id: 'test',
  name: '冬日',
  directory: '/test',
  version: 'one',
  trigger: 'j',
  task_type: 'portrait',
  base_model: 'demo',
  defaults: {},
  last_root: '/images',
  items: ['a', 'b'].map((id) => ({ ...row, id })),
}
const data: Record<string, unknown> = {
  '/api/health': { status: 'ok' },
  '/api/registry/models': { items: [{ id: 'demo', name: '合成模型', status: 'executable' }] },
  '/api/registry/task-types': { items: [{ id: 'portrait', name: '角色', triggers: ['skin'] }] },
  '/api/projects': { items: [{ id: 'test', name: '冬日' }] },
  '/api/projects/test': project,
}
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
it('opens by id and serializes edits on the selected region while a save is pending', async () => {
  let resolve!: (res: Response) => void
  const saves: string[] = []
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    if (init.method === 'PATCH') {
      saves.push(String(init.body))
      return new Promise<Response>((done) => {
        resolve = done
      })
    }
    return Response.json(data[path])
  })
  render(<App />)
  fireEvent.click(await screen.findByText('冬日'))
  const tiles = await screen.findAllByRole('button', { name: /same.png/ })
  expect(tiles).toHaveLength(2)
  fireEvent.click(tiles[1])
  fireEvent.click(screen.getByText(/从新工作台排除/))
  fireEvent.click(screen.getByText('保存更改'))
  fireEvent.keyDown(window, { key: 's', ctrlKey: true })
  expect(saves.map((v) => JSON.parse(v))).toEqual([
    { version: 'one', items: [{ id: 'b', excluded: true }] },
  ])
  await act(async () =>
    resolve(
      Response.json({
        ...project,
        version: 'two',
        items: [project.items[0], { ...project.items[1], excluded: true }],
      }),
    ),
  )
  expect(screen.getByText(/已保存.*1 项参与/)).toBeTruthy()
})

it('keeps drafts after a 409 and applies only checked fields to the new version', async () => {
  const writes: unknown[] = []
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    if (init.method === 'PATCH') {
      writes.push(JSON.parse(String(init.body)))
      return writes.length === 1
        ? Response.json({ detail: 'stale_version' }, { status: 409 })
        : Response.json({ ...project, version: 'three' })
    }
    if (path.endsWith('/test') && writes.length)
      return Response.json({ ...project, version: 'two', items: [project.items[0]] })
    return Response.json(data[path])
  })
  render(<App />)
  fireEvent.click(await screen.findByText('冬日'))
  fireEvent.change(await screen.findByLabelText(/单项皮肤词/), { target: { value: 'custom' } })
  fireEvent.click(screen.getAllByRole('button', { name: /same.png/ })[1])
  fireEvent.click(screen.getByText(/从新工作台排除/))
  fireEvent.click(screen.getByText('保存更改'))
  fireEvent.click(await screen.findByText('读取最新版本'))
  expect(await screen.findByText(/目标已不存在/)).toBeTruthy()
  const boxes = screen.getAllByRole('checkbox') as HTMLInputElement[]
  expect(boxes.map((x) => [x.disabled, x.checked])).toEqual([
    [false, false],
    [true, false],
  ])
  fireEvent.click(boxes[0])
  fireEvent.click(screen.getByText('确认选择'))
  expect(writes.length).toBe(1)
  fireEvent.click(screen.getByText('保存更改'))
  expect(writes[1]).toEqual({ version: 'two', items: [{ id: 'a', word: 'custom' }] })
  await screen.findByText('更改已保存')
})

it('does not replay a write after a lost response and reloads by project ID', async () => {
  let calls = 0
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    if (init.method === 'PATCH') {
      calls++
      throw new Error('private detail')
    }
    return Response.json(data[path])
  })
  render(<App />)
  fireEvent.click(await screen.findByText('冬日'))
  fireEvent.click(await screen.findByText(/设为公共源图/))
  fireEvent.click(screen.getByText('保存更改'))
  await screen.findByText('尚未确认是否保存')
  fireEvent.keyDown(window, { ctrlKey: true, key: 's' })
  fireEvent.click(screen.getByText('读取最新版本'))
  fireEvent.click(await screen.findByText('确认选择'))
  expect(calls).toBe(1)
  expect(screen.queryByText('保存更改')).toBeNull()
  expect(screen.queryByText(/private detail/)).toBeNull()
})

it('uses registry capabilities and authoritative prefixes for flat tasks with folders', async () => {
  vi.stubGlobal('fetch', async (path: string) =>
    Response.json(
      path.endsWith('task-types')
        ? { items: [{ id: 'portrait', name: '新类型', triggers: ['global'] }] }
        : path.endsWith('/test')
          ? { ...project, items: [{ ...project.items[0], prefix: 'server only' }] }
          : data[path],
    ),
  )
  render(<App />)
  fireEvent.click(await screen.findByText('冬日'))
  await screen.findByText('生效前缀')
  expect(screen.getAllByText('server only')).toHaveLength(2)
  expect(screen.queryByText('编辑组词')).toBeNull()
  expect(screen.queryByText(/单项皮肤词/)).toBeNull()
})

it('preserves wizard input across steps, checks the bridge cancel, creates once and reopens by ID', async () => {
  const writes: unknown[] = []
  let reads = 0
  vi.stubGlobal('pywebview', { api: { choose_directory: async () => null } })
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) {
      this.open = true
    },
    close(this: HTMLDialogElement) {
      this.open = false
    },
  })
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    if (path === '/api/hardware/profile') return Response.json({mock:true,missing:[],gpu:null})
    if (path === '/api/hardware/assess') {
      return Response.json({ level: 'ok', required_mib: 4096, reasons: ['显存余量充足'], patch: {} })
    }
    if (init.method === 'POST') {
      if (path.endsWith('/import'))
        return Response.json({ project, added: 1, duplicates: 0, warnings: [] })
      writes.push(JSON.parse(String(init.body)))
      return Response.json({ ...project, items: [] })
    }
    if (path === '/api/projects/test') reads++
    return Response.json(data[path])
  })
  const app = render(<App />)
  fireEvent.click(await screen.findByText('新建项目'))
  await screen.findByText(/推荐训练/)
  expect(screen.getByText(/模拟硬件 · 仅供测试/)).toBeTruthy()
  expect(screen.getByText(/按默认配置估算/)).toBeTruthy()
  expect(screen.getByText(/显存余量充足/)).toBeTruthy()
  expect(screen.queryByText(/本机 · 推荐训练/)).toBeNull()
  fireEvent.click(screen.getByRole('radio', { name: /角色/ }))
  fireEvent.click(screen.getByText('下一步'))
  fireEvent.change(screen.getByLabelText('项目名称'), { target: { value: '冬日' } })
  fireEvent.change(screen.getByLabelText('项目工作目录'), { target: { value: '/test' } })
  await act(async () => fireEvent.click(screen.getByText('改选')))
  fireEvent.change(screen.getByPlaceholderText('例如 janus'), { target: { value: 'j' } })
  fireEvent.click(screen.getByText('上一步'))
  fireEvent.click(screen.getByText('下一步'))
  expect(screen.getByDisplayValue('/test')).toBeTruthy()
  fireEvent.keyDown(screen.getByDisplayValue('j'), { key: 'Enter', isComposing: true })
  expect(writes).toHaveLength(0)
  const name = screen.getByDisplayValue('冬日')
  name.focus()
  fireEvent(screen.getByRole('dialog'), new Event('cancel', { cancelable: true }))
  expect(document.activeElement === screen.getByText('继续填写')).toBe(true)
  fireEvent.click(screen.getByText('继续填写'))
  expect(document.activeElement === name).toBe(true)
  const submit = screen.getByText('创建项目')
  fireEvent.click(submit)
  fireEvent.click(submit)
  await screen.findByText('选择源图目录')
  expect(writes).toEqual([
    { name: '冬日', directory: '/test', trigger: 'j', task_type: 'portrait', base_model: 'demo' },
  ])
  fireEvent.click(screen.getByText('选择源图目录'))
  fireEvent.change(screen.getByLabelText('源图目录'), { target: { value: '/images' } })
  fireEvent.click(screen.getByText('导入到「冬日」'))
  await screen.findByText('已加入 1 张源图')
  expect(screen.getAllByRole('button', { name: /same.png/ })).toHaveLength(2)
  expect(screen.queryByText('项目已创建，选择源图目录')).toBeNull()
  app.unmount()
  render(<App />)
  fireEvent.click(await screen.findByText('冬日'))
  await screen.findByText('生效前缀')
  expect(reads).toBe(1)
})

it('moves between short visual rows by column and updates the inspector', async () => {
  const items = ['common', 'aurora', 'dusk'].flatMap((name, i) =>
    Array.from({ length: [3, 5, 7][i] }, (_, j) => ({
      ...row,
      id: name + j,
      filename: name + j + '.png',
      group_id: name,
      source_group: name,
      shared: i === 0,
    })),
  )
  vi.stubGlobal('fetch', async (path: string) =>
    Response.json(path.endsWith('/test') ? { ...project, items } : data[path]),
  )
  render(<App />)
  fireEvent.click(await screen.findByText('冬日'))
  const tiles = await screen.findAllByRole('button', { name: /\.png/ })
  document.querySelectorAll<HTMLElement>('.tiles').forEach((el) => {
    el.style.gridTemplateColumns = '1fr 1fr 1fr 1fr 1fr'
  })
  function move(from: number, key: string, to: number) {
    tiles[from].focus()
    fireEvent.keyDown(tiles[from], { key })
    expect(document.activeElement === tiles[to]).toBe(true)
    expect(tiles[to].getAttribute('aria-pressed')).toBe('true')
    expect(document.querySelector('aside b')?.textContent).toBe(items[to].filename)
  }
  move(0, 'ArrowDown', 3)
  move(3, 'ArrowUp', 0)
  move(7, 'ArrowUp', 2)
  move(7, 'ArrowDown', 12)
  move(12, 'ArrowDown', 14)
  move(14, 'ArrowUp', 9)
})
