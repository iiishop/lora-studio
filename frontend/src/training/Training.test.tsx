import { afterEach, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { Workbench } from '../Workbench'
import { parse, type Field, type Run, type Snapshot } from './model'
import { Compare } from './Compare'
import { constrain } from './Viewport'

const fields: Field[] = [
  {
    key: 'rate',
    label: '测试速率',
    advanced: false,
    group: '规模',
    type: 'number',
    min: 0,
    max: 1,
  },
]
const project = {
  id: 'demo',
  name: '冬日',
  version: 'one',
  base_model: 'custom',
  task_type: 'portrait',
  trigger: 'winter',
  items: [],
  defaults: {},
}
const registry = {
  models: [
    { id: 'custom', name: '合成模型', status: 'executable', fields },
    { id: 'other', name: '扩展', status: 'template', fields: [] },
  ],
  tasks: [{ id: 'portrait', name: '角色' }],
}
const run: Run = {
  run_id: 'test-1',
  version: 'one',
  model_id: 'custom',
  dry_run: true,
  status: 'running',
  stage: '训练',
  step: 7,
  total: 20,
  loss: null,
  created_at: '2026-12-01',
  updated_at: '2026-12-01',
  params: { rate: 0.05 },
  output_dir: '/output',
  resume: null,
  logs: ['测试日志'],
  log_count: 1,
  checkpoints: [],
  message: '',
}
function setup(runs: Run[] = []) {
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) {
      this.open = true
    },
    close(this: HTMLDialogElement) {
      this.open = false
    },
  })
  const snapshot: Snapshot = {
    version: 'one',
    model_id: 'custom',
    dry_run_available: true,
    params: { rate: 0.05 },
    recommended: { rate: 0.1 },
    sources: 3,
    included: 3,
    excluded: 0,
    runs,
  }
  const writes = vi.fn((path: string, _: unknown): Response | Promise<Response> => {
    if (path.endsWith('preflight'))
      return Response.json({
        version: snapshot.version,
        token: 'test-token',
        checks: [{ key: 'gpu', level: 'warning', message: '资源未知' }],
        included: 3,
        excluded: 0,
        output_dir: '/output',
        sample_count: 1,
      })
    if (path.endsWith('stop')) return Response.json({ ...run, status: 'stopped' })
    return Response.json(run)
  })
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    if (path === '/api/hardware/assess')
      return Response.json({
        level: 'warning',
        required_mib: 8192,
        reasons: ['合成占用'],
        patch: { rate: 0.01 },
      })
    if (init.body) return writes(path, JSON.parse(String(init.body)))
    return Response.json(
      path.endsWith('training')
        ? snapshot
        : path.endsWith('/demo')
          ? { ...project, version: snapshot.version }
          : { items: [project] },
    )
  })
  return { snapshot, writes }
}
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  sessionStorage.clear()
})
async function enter() {
  render(<Workbench {...registry} />)
  fireEvent.click(await screen.findByText('冬日'))
  await screen.findByText('项目已打开')
  fireEvent.click(screen.getByRole('button', { name: /训练与样张对比/ }))
  await screen.findByText('训练配置')
}
it('requires acknowledgement, invalidates tickets on edits, serializes start and reconciles another window', async () => {
  const { snapshot, writes } = setup()
  await enter()
  fireEvent.click(await screen.findByText('演练 dry_run'))
  fireEvent.click(await screen.findByText('运行预检'))
  const start = await screen.findByText('开始演练')
  expect(start.closest('button')?.disabled).toBe(true)
  fireEvent.click(screen.getByText('已了解风险，继续'))
  const input = screen.getByDisplayValue('0.05')
  fireEvent.change(input, { target: { value: '1e-4' } })
  expect(screen.queryByText('开始演练')).toBeNull()
  fireEvent.click(screen.getByText('运行预检'))
  fireEvent.click(await screen.findByText('已了解风险，继续'))
  expect(writes.mock.calls[1][1]).toMatchObject({ params: { rate: 0.0001 }, dry_run: true })
  snapshot.version = 'two'
  writes.mockImplementationOnce(() => Response.json({ detail: 'stale_version' }, { status: 409 }))
  const button = screen.getByText('开始演练')
  fireEvent.click(button)
  fireEvent.click(button)
  await screen.findByText(/项目已更新/)
  expect(writes).toHaveBeenCalledTimes(3)
  expect(screen.getByDisplayValue('1e-4')).toBeTruthy()
  expect(screen.queryByText('开始演练')).toBeNull()
})
it('recovers a live run after refresh, leaves it alone on cancel and closes only after stop', async () => {
  const { writes } = setup([run])
  const confirm_close = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('pywebview', { api: { confirm_close } })
  sessionStorage.setItem('training-project', 'demo')
  render(<Workbench {...registry} />)
  await screen.findByText('测试日志')
  act(() => {
    window.dispatchEvent(new Event('studio-close-request'))
  })
  fireEvent.click(await screen.findByText('留在工作台'))
  expect(writes).not.toHaveBeenCalled()
  expect(confirm_close).not.toHaveBeenCalled()
  act(() => {
    window.dispatchEvent(new Event('studio-close-request'))
  })
  fireEvent.click(await screen.findByText('停止后退出'))
  await waitFor(() => expect(confirm_close).toHaveBeenCalledTimes(1))
  expect(writes.mock.calls).toEqual([['/api/projects/demo/training/stop', { run_id: 'test-1' }]])
})
it('drops a slow poll when the stop receipt arrives first', async () => {
  setup([run])
  sessionStorage.setItem('training-project', 'demo')
  render(<Workbench {...registry} />)
  await screen.findByText('测试日志')
  let release!: (r: Response) => void
  const fetch = window.fetch
  vi.stubGlobal('fetch', (path: string, init: RequestInit) =>
    init.body ? fetch(path, init) : new Promise<Response>((resolve) => (release = resolve)),
  )
  act(() => {
    window.dispatchEvent(new Event('focus'))
  })
  fireEvent.click(screen.getByText('安全停止'))
  fireEvent.click(screen.getByText('继续训练'))
  expect(document.activeElement).toBe(screen.getByRole('button', { name: '安全停止' }))
  fireEvent.click(screen.getByText('安全停止'))
  fireEvent.click(screen.getByText('确认停止'))
  await screen.findByText(/已停止于/)
  await act(async () => release(Response.json({ runs: [run], version: 'one', params: run.params })))
  expect(screen.queryByText('安全停止')).toBeNull()
})
it('keeps the topic fixed and removes missing images immediately', () => {
  const sample = {
    subject: '甲',
    question: '全身',
    seed: 7,
    prompt: 'a',
    width: 20,
    height: 30,
    settings: 'x',
    url: '/a',
  }
  const checkpoints = [1, 2, 3].map((step) => ({
    step,
    resumable: false,
    weight: true,
    reason: '',
    samples: [{ ...sample, seed: step === 1 ? 9 : 7, url: '/' + step }],
  }))
  render(
    <Compare
      runs={[{ ...run, checkpoints }]}
      locked={false}
      resume={() => {}}
      refresh={() => {}}
    />,
  )
  expect(screen.getByAltText('左侧 A').getAttribute('src')).toBe('/2')
  fireEvent.change(screen.getByRole('combobox', { name: '左侧 A' }), {
    target: { value: JSON.stringify([run.run_id, 1]) },
  })
  expect(screen.queryByAltText('左侧 A')).toBeNull()
  expect(screen.getByText('此步没有该种子样张')).toBeTruthy()
  expect(screen.getByAltText('右侧 B').getAttribute('src')).toBe('/3')
  expect(constrain({ scale: 2, x: -1, y: 2 })).toEqual({ scale: 2, x: 0.25, y: 0.75 })
  expect(parse(fields, { rate: '1e' }).errors.rate).toBeTruthy()
})
it('freezes on a lost launch receipt and reconciles without a second start', async () => {
  const { writes, snapshot } = setup()
  await enter()
  fireEvent.click(await screen.findByText('演练 dry_run'))
  fireEvent.click(screen.getByText('运行预检'))
  fireEvent.click(await screen.findByText('已了解风险，继续'))
  const fetch = window.fetch
  let offline = false
  vi.stubGlobal('fetch', (path: string, init: RequestInit) =>
    offline ? Promise.reject(Error()) : fetch(path, init),
  )
  writes.mockImplementationOnce(() => {
    offline = true
    return Promise.reject(Error())
  })
  fireEvent.click(screen.getByText('开始演练'))
  await screen.findByText('重新连接')
  expect(screen.getByText('运行预检').closest('button')?.disabled).toBe(true)
  snapshot.runs = [run]
  offline = false
  fireEvent.click(screen.getByText('重新连接'))
  await screen.findByText('测试日志')
  expect(writes).toHaveBeenCalledTimes(2)
})
it('previews and cancels a template, then replaces fields only on the project receipt', async () => {
  const { writes, snapshot } = setup()
  await enter()
  fireEvent.change(await screen.findByDisplayValue('0.05'), { target: { value: '0.04' } })
  fireEvent.click(screen.getByText('更换基模型'))
  fireEvent.click(screen.getByRole('radio', { name: /扩展/ }))
  fireEvent.click(screen.getByText('取消'))
  expect(screen.getByDisplayValue('0.04')).toBeTruthy()
  fireEvent.click(screen.getByText('更换基模型'))
  fireEvent.click(screen.getByRole('radio', { name: /扩展/ }))
  writes.mockImplementationOnce(() => {
    snapshot.version = 'two'
    snapshot.model_id = 'other'
    snapshot.params = {}
    return Response.json({ ...project, version: 'two', base_model: 'other' })
  })
  fireEvent.click(screen.getByText('确认更换'))
  await screen.findByText('仅模板 · 尚无训练适配器')
  expect(screen.queryByDisplayValue('0.04')).toBeNull()
  expect(screen.queryByText('演练 dry_run')).toBeNull()
  expect(screen.getByText('运行预检').closest('button')?.disabled).toBe(true)
  expect(writes.mock.calls[0][1]).toEqual({ version: 'one', base_model: 'other' })
})
it('resumes only a verified point in its original mode after another preflight', async () => {
  const { writes } = setup([
    {
      ...run,
      status: 'stopped',
      checkpoints: [
        { step: 4, weight: false, resumable: true, samples: [], reason: '' },
        { step: 6, weight: true, resumable: false, samples: [], reason: '' },
      ],
    },
  ])
  await enter()
  fireEvent.click(screen.getByText('运行监控'))
  expect(screen.getByText(/仅权重/)).toBeTruthy()
  expect(screen.queryByText('从第 6 步续训')).toBeNull()
  fireEvent.click(screen.getByText('从第 4 步续训'))
  fireEvent.click(screen.getByText('重新预检'))
  fireEvent.click(await screen.findByText('已了解风险，继续'))
  fireEvent.click(screen.getByText('从第 4 步续训演练'))
  await screen.findByText('测试日志')
  expect(writes.mock.calls).toEqual([
    [
      '/api/projects/demo/training/preflight',
      {
        version: 'one',
        params: run.params,
        resume: { run_id: run.run_id, step: 4 },
        dry_run: true,
      },
    ],
    [
      '/api/projects/demo/training/resume',
      { version: 'one', token: 'test-token', acknowledge: true },
    ],
  ])
})

it('keeps public and named 通用 samples distinct across runs even when their order changes', () => {
  const samples = ['', '通用', 'snow'].flatMap((subject_id) =>
    ['纯词', '全身', '半身'].map((question) => ({
      subject_id,
      subject: subject_id || '通用',
      question,
      prompt: subject_id ? 'hero, ' + subject_id : 'hero',
      seed: 23,
      width: 256,
      height: 256,
      settings: 'x',
      url: '/' + (subject_id || 'public') + question,
    })),
  )
  const runs = ['a', 'b'].map((run_id) => ({
    ...run,
    run_id,
    checkpoints: [
      {
        step: 10,
        resumable: true,
        weight: false,
        reason: '',
        samples: (run_id === 'a' ? samples : [...samples].reverse()).map((s) => ({
          ...s,
          url: '/' + run_id + s.url,
        })),
      },
    ],
  }))
  render(<Compare runs={runs} resume={() => {}} locked={false} refresh={() => {}} />)
  const menu = screen.getByLabelText('主体、题目和固定种子') as HTMLSelectElement
  expect(menu.options).toHaveLength(9)
  for (const [name, src] of [
    ['公共主体', 'public'],
    ['皮肤「通用」', '通用'],
  ]) {
    const option = Array.from(menu.options).find((o) => o.text === name + ' · 纯词 · 种子 23')!
    fireEvent.change(menu, { target: { value: option.value } })
    expect(screen.getByAltText('左侧 A').getAttribute('src')).toBe('/b/' + src + '纯词')
    expect(screen.getByAltText('右侧 B').getAttribute('src')).toBe('/a/' + src + '纯词')
  }
  const expand = screen.getAllByText('展开')[1]
  fireEvent.click(expand)
  fireEvent.keyDown(window, { key: 'Escape' })
  expect(document.activeElement).toBe(expand)
})

it('never silently picks the first of two ambiguous historical subjects', () => {
  const sample = {
    subject: '通用',
    question: '纯词',
    prompt: 'hero',
    seed: 23,
    width: 256,
    height: 256,
    settings: 'x',
    url: '/green',
  }
  const cp = {
    step: 10,
    resumable: true,
    weight: false,
    reason: '',
    samples: [sample, { ...sample, prompt: 'hero, 通用', url: '/blue' }],
  }
  render(
    <Compare
      runs={[{ ...run, checkpoints: [cp] }]}
      resume={() => {}}
      locked={false}
      refresh={() => {}}
    />,
  )
  expect(screen.getByText(/重名题目已隐藏/)).toBeTruthy()
  expect(screen.queryByAltText('左侧 A')).toBeNull()
})

it('applies hardware advice to the draft only and invalidates the previous ticket', async () => {
  const { writes } = setup()
  await enter()
  fireEvent.click(await screen.findByText('运行预检'))
  fireEvent.click(await screen.findByText('已了解风险，继续'))
  fireEvent.click(await screen.findByText('一键应用降压配置'))
  expect(screen.queryByText('已了解风险，继续')).toBeNull()
  expect(screen.getByDisplayValue('0.01')).toBeTruthy()
  expect(writes).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByText('运行预检'))
  expect(writes.mock.calls[1][1]).toMatchObject({ params: { rate: 0.01 } })
})

it('keeps export-only engines out of real training and invalidates previews on edits', async () => {
  const { writes, snapshot } = setup()
  const models = [
    { ...registry.models[0], capabilities: { export: true, train: false, dry_run: true } },
  ]
  render(<Workbench models={models} tasks={registry.tasks} />)
  fireEvent.click(await screen.findByText('冬日'))
  await screen.findByText('项目已打开')
  fireEvent.click(screen.getByRole('button', { name: /训练与样张对比/ }))
  const apply = await screen.findByText('智能推荐参数')
  fireEvent.click(apply)
  expect(screen.getByDisplayValue('0.1')).toBeTruthy()
  expect(screen.queryByText(/真实训练/)).toBeNull()
  const receipt = {
    version: 'one',
    checks: [],
    output_dir: '/planned',
    preview: { 'run.toml': 'rate = 0.1' },
  }
  writes.mockImplementationOnce(() => Response.json(receipt))
  fireEvent.click(screen.getByText('预览配置'))
  await screen.findByText('rate = 0.1')
  expect(writes.mock.calls[0][1]).toEqual({ version: 'one', params: snapshot.recommended })
  fireEvent.click(screen.getByText('返回配置'))
  fireEvent.change(screen.getByDisplayValue('0.1'), { target: { value: '0.03' } })
  expect(screen.queryByText('rate = 0.1')).toBeNull()
  writes.mockImplementationOnce(() =>
    Response.json({ ...receipt, exported: true, output_dir: '/actual', commands: [['train']] }),
  )
  const button = screen.getByText('导出配置包')
  fireEvent.click(button)
  fireEvent.click(button)
  await screen.findByText('/actual')
  expect(writes).toHaveBeenCalledTimes(2)
  expect(writes.mock.calls[1][1]).toEqual({ version: 'one', params: { rate: 0.03 } })
  fireEvent.click(screen.getByText('返回配置'))
  fireEvent.click(screen.getByText('运行预检'))
  await screen.findByText('开始演练')
  expect(writes.mock.calls[2][1]).toMatchObject({ dry_run: true })
})

it('allows export without a rehearsal server and rejects a stale export receipt', async () => {
  const { writes, snapshot } = setup()
  snapshot.dry_run_available = false
  const models = [
    { ...registry.models[0], capabilities: { export: true, train: false, dry_run: true } },
  ]
  render(<Workbench models={models} tasks={registry.tasks} />)
  fireEvent.click(await screen.findByText('冬日'))
  await screen.findByText('项目已打开')
  fireEvent.click(screen.getByRole('button', { name: /训练与样张对比/ }))
  await screen.findByText(/演练未启用/)
  expect(screen.getByText('运行预检').closest('button')?.disabled).toBe(true)
  writes.mockImplementationOnce(() =>
    Response.json({ version: 'other', exported: true, output_dir: '/wrong', checks: [] }),
  )
  fireEvent.click(screen.getByText('导出配置包'))
  await screen.findByText(/项目或预检已过期/)
  expect(screen.queryByText('/wrong')).toBeNull()
  expect(writes).toHaveBeenCalledTimes(1)
})

it('protects manual values from either recommendation entry and undoes only selected changes', async () => {
  const { snapshot } = setup()
  const models = [
    {
      ...registry.models[0],
      fields: [
        { ...fields[0], key: 'steps', label: '目标总步数', max: 1000 },
        { ...fields[0], key: 'every', label: '保存间隔', max: 1000 },
        { ...fields[0], key: 'output', label: '输出目录', type: 'directory' as const },
      ],
    },
  ]
  snapshot.params = { steps: 30, every: 6, output: '/old' }
  snapshot.recommended = { steps: 60, every: 12, output: '/default' }
  render(<Workbench models={models} tasks={registry.tasks} />)
  fireEvent.click(await screen.findByText('冬日'))
  await screen.findByText('项目已打开')
  fireEvent.click(screen.getByRole('button', { name: /训练与样张对比/ }))
  for (const [original, value] of [
    ['30', '80'],
    ['6', '10'],
    ['/old', '/custom'],
  ]) {
    fireEvent.change(await screen.findByDisplayValue(original), { target: { value } })
  }
  for (const title of ['智能推荐参数', '查看推荐差异']) {
    fireEvent.click(screen.getByText(title))
    const steps = screen.getByRole('checkbox', { name: /目标总步数/ }) as HTMLInputElement
    expect(steps.checked).toBe(false)
    expect((screen.getByRole('checkbox', { name: /保存间隔/ }) as HTMLInputElement).checked).toBe(
      false,
    )
    fireEvent.click(steps)
    fireEvent.click(screen.getByText('应用推荐值'))
    expect(screen.getByDisplayValue('60')).toBeTruthy()
    expect(screen.getByDisplayValue('10')).toBeTruthy()
    fireEvent.click(screen.getByText('撤销推荐'))
    for (const original of ['80', '10', '/custom'])
      expect(screen.getByDisplayValue(original)).toBeTruthy()
  }
})

it('separates empty presets from training and export readiness', async () => {
  const { snapshot } = setup()
  snapshot.included = 0
  snapshot.dry_run_available = false
  snapshot.recommendation = {
    count: 0,
    level: 'trial',
    epochs: null,
    mock: true,
    reasons: [],
    budget_mib: 14161,
  }
  const models = [
    { ...registry.models[0], capabilities: { export: true, train: false, dry_run: true } },
  ]
  render(<Workbench models={models} tasks={registry.tasks} />)
  fireEvent.click(await screen.findByText('冬日'))
  await screen.findByText('项目已打开')
  fireEvent.click(screen.getByRole('button', { name: /训练与样张对比/ }))
  await screen.findByText('默认预设 · 补齐样本后重新推荐')
  expect(screen.queryByText(/可试跑/)).toBeNull()
  expect(screen.queryByText(/导出 · 演练/)).toBeNull()
  expect(screen.getByText('导出配置包').closest('button')?.disabled).toBe(true)
  expect(screen.getByText('预览配置').closest('button')?.disabled).toBe(false)
})

it('shows only the latest resumable step and retains ordered comparison across stations', async () => {
  const { writes } = setup([
    {
      ...run,
      status: 'stopped',
      checkpoints: [2, 4, 6].map((step) => ({
        step,
        weight: true,
        resumable: step !== 6,
        samples: [],
        reason: '',
      })),
    },
  ])
  await enter()
  expect(await screen.findByText('载入 4 步断点')).toBeTruthy()
  fireEvent.click(screen.getByText('版本与样张'))
  const left = screen.getByRole('combobox', { name: '左侧 A' }) as HTMLSelectElement
  const id = JSON.stringify([run.run_id, 2])
  fireEvent.change(left, { target: { value: id } })
  fireEvent.click(screen.getByRole('button', { name: /项目与配置/ }))
  fireEvent.click(screen.getByRole('button', { name: /训练与样张对比/ }))
  expect((screen.getByRole('combobox', { name: '左侧 A' }) as HTMLSelectElement).value).toBe(id)
  fireEvent.click(screen.getByText('训练配置'))
  fireEvent.click(screen.getByText('载入 4 步断点'))
  expect(writes).not.toHaveBeenCalled()
})
