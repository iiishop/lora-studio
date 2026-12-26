import { recover } from './Reconcile'
import { Batch } from './Batch'
import { catalog } from './model'
import { afterEach, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { Workbench } from '../Workbench'
import { resolve } from './Library'
import { summary, type Settings, type Job } from './model'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})
function data(): import('./model').State {
  const items = ['a', 'b'].map((id) => ({
    id,
    source_id: 's',
    legacy_full: false,
    has_results: false,
    region: null,
    source_group: id,
    group_word: id,
    word: id,
    shared: false,
    excluded: false,
    prefix: 'hero, ' + id,
    filename: 'same.png',
    crop_id: id,
    parts: [],
    group_id: id,
    group: id,
  }))
  const project = {
    task_type: 'character',
    base_model: 'moss',
    directory: '',
    defaults: {},
    last_root: '',
    id: 'demo',
    version: '1',
    name: '合成项目',
    trigger: 'hero',
    items,
  }
  const groups = Object.fromEntries(
    ['shared', 'a', 'b'].map((k) => [k, { terms: [], notes: '', refs: [] }]),
  )
  const settings: Settings = { groups, excluded: [], mode: '中', label_line: false }
  const rows = items.map((x) => ({
    crop_id: x.id,
    crop_version: 'v' + x.id,
    item_id: x.id,
    group: x.id,
    prefix: 'hero, ' + x.id,
    texts: {},
    lines: [],
    errors: {},
    review: [],
    blocked: false,
    vision: [512, 512],
  }))
  return {
    project,
    settings,
    rows,
    conflicts: [],
    skipped: {},
    blip_available: false,
    job: null,
    pending: [],
    candidates: [],
    label_percent: null,
    endpoint: {
      backend: 'openai',
      model: 'synthetic',
      base_url: 'http://127.0.0.1:11434/v1',
      timeout: 90,
      concurrency: 1,
      has_key: true,
    },
  }
}
async function setup(review = true, state = data()) {
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) {
      this.open = true
    },
    close(this: HTMLDialogElement) {
      this.open = false
    },
  })
  const p = state.project
  const starts: unknown[] = [],
    saves: unknown[] = []
  let settle!: (response: Response) => void
  vi.stubGlobal(
    'fetch',
    vi.fn(async (path: string, init: RequestInit) => {
      const body = init.body && JSON.parse(String(init.body))
      if (path.endsWith('/test')) return Response.json({ ok: true, error: '' })
      if (path.endsWith('/cancel')) return new Promise<Response>((done) => (settle = done))
      if (path.endsWith('/plan'))
        return Response.json({
          token: 'one',
          targets: [{ ...state.rows[0], slot: '中', messages: [] }],
        })
      if (path.endsWith('/start') || path.endsWith('/save')) {
        if (path.endsWith('/save')) saves.push(body)
        else starts.push(body)
        return new Promise<Response>((done) => (settle = done))
      }
      if (path.endsWith('/preview')) {
        const result = structuredClone(state)
        const target = result.rows.find((r) => r.crop_id === body.edit?.crop_id)
        if (target) Object.assign(target.texts, body.edit.texts)
        return Response.json({ state: result, messages: [] })
      }
      return Response.json(
        path.endsWith('/projects') ? { items: [p] } : path.endsWith('/demo') ? p : state,
      )
    }),
  )
  render(<Workbench tasks={[]} models={[]} />)
  fireEvent.click(await screen.findByText('合成项目'))
  fireEvent.click(
    await screen.findByRole('button', { name: review ? /正式打标审阅/ : /词库与打标准备/ }),
  )
  await screen.findByRole('button', { name: '配置视觉端点' })
  return {
    starts,
    saves,
    lost: () => act(async () => settle(new Response(null, { status: 503 }))),
    cancelled: () => act(async () => settle(Response.json(state))),
    conflict: () =>
      act(async () => settle(Response.json({ detail: 'stale_version' }, { status: 409 }))),
  }
}
it('sends the reviewed token once, requires fresh scope after another window writes', async () => {
  const { starts, conflict } = await setup()
  fireEvent.click(screen.getByText('核对打标范围'))
  const send = await screen.findByText('确认发送 1 个选区')
  expect(document.activeElement?.textContent).toBe('返回修改')
  act(() => {
    send.click()
    send.click()
  })
  expect(starts).toEqual([{ token: 'one', version: '1' }])
  await conflict()
  expect(screen.queryByText('确认发送 1 个选区')).toBeNull()
  expect(screen.getByText('核对打标范围').closest('button')?.disabled).toBe(true)
  fireEvent.click(screen.getByText('重新读取'))
  await waitFor(() =>
    expect(screen.getByText('核对打标范围').closest('button')?.disabled).toBe(false),
  )
})
it('keeps separate drafts for two crops of the same file and retains manual text after 409', async () => {
  const { saves, conflict } = await setup()
  const field = () => screen.getByLabelText('中档正文') as HTMLTextAreaElement
  fireEvent.change(field(), { target: { value: 'first' } })
  fireEvent.click(screen.getByRole('button', { name: /框 2/ }))
  expect(field().value).toBe('')
  fireEvent.change(field(), { target: { value: 'second' } })
  fireEvent.click(screen.getByRole('button', { name: /框 1/ }))
  expect(field().value).toBe('first')
  fireEvent.keyDown(window, { key: 's', ctrlKey: true })
  expect(saves).toEqual([
    { version: '1', edit: { crop_id: 'a', crop_version: 'va', texts: { 中: 'first' } } },
  ])
  await conflict()
  expect(field().value).toBe('first')
  expect(screen.getByText('放弃草稿并重新读取')).toBeTruthy()
})
it('drops the temporary key on destination changes and never hydrates the stored key', async () => {
  await setup(false)
  fireEvent.click(screen.getByText(/本机 · 127/))
  fireEvent.click(screen.getByText('更换'))
  const field = () => screen.getByLabelText(/API Key/) as HTMLInputElement
  expect(field().type).toBe('password')
  fireEvent.change(field(), { target: { value: 'synthetic' } })
  fireEvent.change(screen.getByLabelText('服务地址'), {
    target: { value: 'https://example.invalid' },
  })
  expect(field().value).toBe('')
  expect(screen.getByText(/保存将清除旧密钥/)).toBeTruthy()
})
it('resolves the server-normalized owners atomically without mutating the saved library', () => {
  const { settings } = data()
  settings.groups.a.terms = ['Silver-Bow']
  settings.groups.b.terms = ['silver bow']
  const next = resolve(
    settings,
    {
      key: 'silver bow',
      owners: [
        { group: 'a', term: 'Silver-Bow' },
        { group: 'b', term: 'silver bow' },
      ],
    },
    'exclude',
  )
  expect(next.excluded).toEqual(['Silver-Bow'])
  expect(next.groups.b.terms).toEqual([])
  expect(next.groups.a.terms).toEqual([])
  expect(settings.groups.a.terms).toEqual(['Silver-Bow'])
})
it('counts partial failures once per crop and keeps uncertain outcomes distinct', () => {
  const job = {
    entries: [
      ['a', 'success'],
      ['a', 'failed'],
      ['b', 'unknown'],
      ['c', 'cancelled'],
      ['d', 'running'],
    ].map(([crop_id, status]) => ({ crop_id, status })),
  } as Job
  expect(summary(job)).toEqual({
    total: 4,
    failed: 1,
    check: 1,
    cancelled: 1,
    remaining: 1,
    success: 0,
  })
})
it('keeps an unchanged draft through explicit conflict reconciliation', async () => {
  const { conflict } = await setup()
  fireEvent.change(screen.getByLabelText('中档正文'), { target: { value: 'manual' } })
  fireEvent.keyDown(window, { key: 's', ctrlKey: true })
  await conflict()
  fireEvent.click(screen.getByText('读取最新并核对草稿'))
  await screen.findByText('保留可恢复的草稿')
  fireEvent.click(screen.getByText('保留可恢复的草稿'))
  expect((screen.getByLabelText('中档正文') as HTMLTextAreaElement).value).toBe('manual')
  expect(screen.getByText('保存当前 · Ctrl+S').closest('button')?.disabled).toBe(false)
})

it('never rebases edits onto recropped or changed slots, including same-name imports', () => {
  const base = data(),
    latest = data()
  const edits = {
    a: { crop_id: 'a', crop_version: 'va', texts: { 短: 'draft', 中: 'manual' } },
    b: { crop_id: 'b', crop_version: 'vb', texts: { 短: 'other' } },
  }
  latest.rows[1].crop_version = 'recropped'
  latest.rows[0].texts = { 短: 'newer' }
  const result = recover(base, latest, edits, base.settings)
  expect(result.settings).toBeUndefined()
  expect(result.edits).toEqual({ a: { ...edits.a, texts: { 中: 'manual' } } })
})

it('keeps remaining cancelled slots visible after a successful retry without inflating progress', () => {
  const state = data()
  const entry = {
    ...state.rows[0],
    slot: '中' as const,
    overwrite: false,
    error: '',
    status: 'success' as const,
  }
  const job: Job = { id: 'retry', status: 'done', entries: [entry] }
  const pending = [{ ...entry, crop_id: 'b', crop_version: 'vb', status: 'cancelled' as const }]
  const plan = vi.fn()
  render(
    <Batch
      state={{ ...state, job, pending }}
      names={catalog(state.project)}
      busy={false}
      plan={plan}
      cancel={vi.fn()}
      locate={vi.fn()}
    />,
  )
  fireEvent.click(screen.getByRole('button', { name: /继续未执行项/ }))
  expect(plan).toHaveBeenCalledWith('resume')
  expect(summary(job).total).toBe(1)
  expect(screen.queryByText('重试失败项')).toBeNull()
})

it.each(['same slot', 'other slot', 'settings'])(
  'checks a delayed cancel receipt against the draft baseline – %s',
  async (scenario) => {
    const state = data()
    state.job = {
      id: 'job',
      status: 'running',
      entries: [{ ...state.rows[0], slot: '中', overwrite: false, status: 'running', error: '' }],
    }
    const settings = scenario === 'settings'
    const { cancelled, saves } = await setup(!settings, state)
    if (!settings) fireEvent.click(screen.getByRole('button', { name: /^短/ }))
    const field = screen.getByLabelText(settings ? '项目指导' : '短档正文') as HTMLTextAreaElement
    fireEvent.change(field, { target: { value: 'draft A' } })
    fireEvent.click(screen.getByText('取消任务'))
    state.job.status = 'done'
    state.job.entries[0].status = 'success'
    state.project.version = '2'
    state.rows[0].texts.中 = 'generated'
    if (settings) state.settings.groups.shared.notes = 'saved B'
    else state.rows[0].texts[scenario === 'same slot' ? '短' : '长'] = 'saved B'
    await cancelled()
    expect(field.value).toBe('draft A')
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    if (scenario === 'other slot') {
      expect(saves).toEqual([
        { version: '2', edit: { crop_id: 'a', crop_version: 'va', texts: { 短: 'draft A' } } },
      ])
    } else {
      expect(saves).toEqual([])
      expect(screen.getByText('读取最新并核对草稿')).toBeTruthy()
      expect(
        screen.getByText(settings ? '保存准备设置' : '保存当前 · Ctrl+S').closest('button')
          ?.disabled,
      ).toBe(true)
    }
  },
)

it('keeps the external test disclosure and result with the test action', async () => {
  const state = data()
  state.endpoint!.base_url = 'https://vision.example.invalid/v1'
  await setup(false, state)
  fireEvent.click(screen.getByRole('button', { name: '配置视觉端点' }))
  const footer = screen.getByText('测试连接').closest('footer')!
  expect(footer.textContent).toContain('vision.example.invalid')
  expect(footer.textContent).toContain('合成图和测试指令')
  expect(footer.textContent).toContain('可能收费')
  fireEvent.click(screen.getByText('测试连接'))
  await screen.findByText(/识图测试通过/)
  expect(footer.textContent).toContain('识图测试通过')
})

it('keeps send authorization beside the action and restores focus after cancelling', async () => {
  const state = data()
  state.endpoint!.base_url = 'https://vision.example.invalid/v1'
  await setup(true, state)
  const trigger = screen.getByText('核对打标范围')
  trigger.focus()
  fireEvent.click(trigger)
  const footer = (await screen.findByText('确认发送 1 个选区')).closest('footer')!
  expect(footer.textContent).toContain('synthetic · vision.example.invalid')
  expect(footer.textContent).toContain('可能收费')
  expect(footer.textContent).toContain('1 个选区 · 1 档 · 备份后覆盖 0 档')
  fireEvent(screen.getByRole('dialog'), new Event('cancel', { cancelable: true }))
  expect(document.activeElement).toBe(trigger)
})

it.each(['cancelled', 'failed', 'success'] as const)(
  'reports %s using slot counts and reserves the green check for full success',
  async (outcome) => {
    const state = data()
    const item = { ...state.rows[0], overwrite: false, error: '' }
    state.job = {
      id: 'job',
      status: 'running',
      entries: [
        { ...item, slot: '中', status: 'success' },
        { ...item, slot: '长', status: 'running' },
      ],
    }
    const { cancelled } = await setup(true, state)
    fireEvent.click(screen.getByText('取消任务'))
    state.job.status = outcome === 'cancelled' ? 'cancelled' : 'done'
    state.job.entries[1].status = outcome
    await cancelled()
    const toast = document.querySelector('.toast')!
    expect(toast.textContent).toContain(
      {
        cancelled: '已停止 · 1 档成功 · 1 档未执行',
        failed: '1 档成功 · 1 档失败',
        success: '2 档成功',
      }[outcome],
    )
    expect(toast.classList.contains('caution')).toBe(outcome !== 'success')
    expect(!!toast.querySelector('.lucide-circle-check')).toBe(outcome === 'success')
  },
)

it('keeps the desktop open until the label job has stopped and respects close cancellation', async () => {
  const state = data()
  state.job = {
    id: 'job',
    status: 'running',
    entries: [{ ...state.rows[0], slot: '中', overwrite: false, status: 'running', error: '' }],
  }
  const confirm_close = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('pywebview', { api: { confirm_close } })
  const { cancelled } = await setup(true, state)
  act(() => {
    window.dispatchEvent(new Event('studio-close-request'))
  })
  fireEvent.click(screen.getByText('留在工作台'))
  act(() => {
    window.dispatchEvent(new Event('studio-close-request'))
  })
  fireEvent.click(screen.getByText('停止派发后退出'))
  expect(confirm_close).not.toHaveBeenCalled()
  state.job.status = 'cancelled'
  state.job.entries[0].status = 'cancelled'
  await cancelled()
  expect(confirm_close).toHaveBeenCalledTimes(1)
})

it('opens the exact crop and conflict from diagnostics even with matching filenames', async () => {
  const state = data()
  state.conflicts = [
    {
      key: 'blue',
      owners: [
        { group: 'a', term: 'blue' },
        { group: 'b', term: 'Blue' },
      ],
    },
  ]
  state.settings.mode = '混合'
  state.rows[1].texts = { 中: 'existing', 长: 'existing' }
  await setup(true, state)
  const fetch = window.fetch
  vi.stubGlobal('fetch', (path: string, init: RequestInit) =>
    path.endsWith('/diagnostics')
      ? Response.json({
          version: '1',
          summary: { errors: 2, warnings: 0, passed: 1 },
          groups: [],
          tags: [],
          issues: [
            {
              code: 'missing',
              level: 'error',
              message: '漏标',
              targets: [{ ...state.rows[1], source_id: 's' }],
            },
            { code: 'conflict', level: 'error', message: '冲突', key: 'blue', targets: [] },
          ],
        })
      : fetch(path, init),
  )
  const open = () => fireEvent.click(screen.getByRole('button', { name: '数据集体检' }))
  open()
  fireEvent.click(await screen.findByText(/审阅 · same.png/))
  expect((await screen.findByRole('button', { name: /框 2/ })).getAttribute('aria-pressed')).toBe(
    'true',
  )
  expect(document.activeElement).toBe(screen.getByLabelText('短档正文'))
  open()
  fireEvent.click(await screen.findByText(/调解「blue」/))
  const target = await screen.findByText('归一结果 · blue')
  expect(document.activeElement).toBe(target)
  expect(target.closest('details')?.open).toBe(true)
  open()
  const link = await screen.findByText(/审阅 · same.png/)
  state.rows[1].crop_version = 'replaced'
  fireEvent.click(link)
  expect(await screen.findByText(/体检目标已变化/)).toBeTruthy()
  expect(screen.queryByLabelText('短档正文')).toBeNull()
})

it('disables the diagnostics shortcut until a review save settles', async () => {
  const { saves, cancelled: finishSave } = await setup()
  const shortcut = screen.getByRole('button', { name: '数据集体检' }) as HTMLButtonElement
  fireEvent.change(screen.getByLabelText('中档正文'), { target: { value: 'moonlight' } })
  fireEvent.click(screen.getByText('保存当前 · Ctrl+S'))
  expect(saves).toHaveLength(1)
  expect(shortcut.disabled).toBe(true)
  await finishSave()
  expect(shortcut.disabled).toBe(false)
})

it('keeps review focus through a delayed save, respects IME and avoids empty writes', async () => {
  const { saves, cancelled } = await setup()
  const field = screen.getByLabelText('中档正文') as HTMLTextAreaElement
  field.focus()
  fireEvent.change(field, { target: { value: 'snow' } })
  fireEvent.keyDown(field, { key: 'Enter', metaKey: true, isComposing: true })
  fireEvent.keyDown(field, { key: 'Enter', ctrlKey: true, repeat: true })
  expect(saves).toHaveLength(0)
  fireEvent.click(screen.getByText('保存并下一项'))
  expect(field.value).toBe('snow')
  await cancelled()
  expect(field.value).toBe('')
  expect(document.activeElement).toBe(field)
  fireEvent.keyDown(field, { key: 'Enter', metaKey: true })
  expect(saves).toHaveLength(1)
  await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText('状态筛选')))
})

it('scopes literal replacement to checked rows and reconciles a stale batch', async () => {
  const state = data()
  for (const row of state.rows) row.texts.中 = 'Snow . Snow'
  const { saves, conflict } = await setup(true, state)
  fireEvent.click(screen.getByText('批量操作'))
  fireEvent.change(screen.getByLabelText('查找'), { target: { value: '.' } })
  fireEvent.change(screen.getByLabelText('替换为'), { target: { value: '$&' } })
  fireEvent.click(screen.getByText('预览改词'))
  fireEvent.click(await screen.findByLabelText(/包含.*框 2/))
  fireEvent.click(screen.getByText('应用到 1 框 · 1 处'))
  expect(saves).toEqual([
    { version: '1', edits: [{ crop_id: 'a', crop_version: 'va', texts: { 中: 'Snow $& Snow' } }] },
  ])
  await conflict()
  expect(await screen.findByText(/未确认 1/)).toBeTruthy()
  expect(saves).toHaveLength(1)
})

it('scopes help, G navigation and review keys to non-editable focus', async () => {
  await setup()
  const field = screen.getByLabelText('中档正文')
  fireEvent.keyDown(field, { key: '?' })
  expect(screen.queryByRole('dialog')).toBeNull()
  const main = screen.getByRole('main')
  main.focus()
  fireEvent.keyDown(main, { key: '?' })
  fireEvent.click(screen.getByLabelText('启用单字符快捷键'))
  fireEvent.click(screen.getByLabelText('关闭'))
  fireEvent.keyDown(main, { key: 'g' })
  expect(screen.queryByText('转到步骤 1–6')).toBeNull()
  fireEvent.click(screen.getByText('快捷键'))
  fireEvent.click(screen.getByLabelText('启用单字符快捷键'))
  fireEvent.click(screen.getByLabelText('关闭'))
  fireEvent.keyDown(main, { key: 'g' })
  fireEvent.keyDown(main, { key: '4' })
  expect(await screen.findByRole('heading', { name: '词库与打标准备' })).toBeTruthy()
})

it('does not expand a checked group or reuse its selection after filtering', async () => {
  const state = data()
  state.rows[1].group = 'a'
  const { starts } = await setup(true, state)
  fireEvent.click(screen.getByLabelText(/勾选.*框 2/))
  fireEvent.click(screen.getByText('批量操作'))
  fireEvent.click(screen.getByText('按组重打'))
  fireEvent.click(screen.getByText('核对重打范围'))
  await screen.findByText('请核对最新版本。')
  const calls = vi.mocked(globalThis.fetch).mock.calls
  const plan = calls.find(([url]) => String(url).endsWith('/plan'))!
  expect(JSON.parse(String(plan[1]?.body))).toEqual({
    version: '1',
    scope: 'group',
    group: 'a',
    slot: '中',
    crop_ids: ['b'],
    overwrite: false,
  })
  expect(starts).toHaveLength(0)
  fireEvent.change(screen.getByLabelText('分组筛选'), { target: { value: 'a' } })
  expect((screen.getByLabelText(/勾选.*框 2/) as HTMLInputElement).checked).toBe(false)
})

it('reconciles a lost batch receipt without double prefixing', async () => {
  const state = data()
  state.rows[0].texts.中 = 'sky'
  const { saves, lost } = await setup(true, state)
  fireEvent.click(screen.getByText('批量操作'))
  fireEvent.click(screen.getByText('加前后缀'))
  fireEvent.change(screen.getByLabelText('前缀'), { target: { value: 'blue ' } })
  fireEvent.click(screen.getByText('预览改词'))
  fireEvent.click(await screen.findByText('应用到 1 框 · 1 处'))
  state.rows[0].texts.中 = 'blue sky'
  state.project.version = '2'
  await lost()
  expect(await screen.findByText(/已核对 1 框正文一致/)).toBeTruthy()
  expect(saves).toHaveLength(1)
  expect((screen.getByLabelText('中档正文') as HTMLTextAreaElement).value).toBe('blue sky')
})
