export type Field = {
  key: string
  label: string
  group: string
  advanced: boolean
  type: 'integer' | 'number' | 'boolean' | 'select' | 'text' | 'directory'
  min?: number
  max?: number
  step?: number
  options?: string[]
  unit?: string
}
export type Params = Record<string, string | number | boolean>
export type Resume = { run_id: string; step: number }
export type Sample = {
  subject_id?: string
  subject: string
  question: string
  prompt: string
  seed: number
  width: number
  height: number
  settings: string
  url: string
}
export type Checkpoint = {
  step: number
  weight: boolean
  resumable: boolean
  reason: string
  samples: Sample[]
}
export type Run = {
  run_id: string
  version: string
  model_id: string
  dry_run: boolean
  status: 'running' | 'stopping' | 'stopped' | 'completed' | 'failed' | 'unverified'
  stage: string
  step: number
  total: number
  loss: number | null
  created_at: string
  updated_at: string
  params: Params
  output_dir: string
  resume: Resume | null
  logs: string[]
  log_count: number
  checkpoints: Checkpoint[]
  message: string
}
export type Snapshot = {
  version: string
  model_id: string
  dry_run_available: boolean
  params: Params
  recommended: Params
  recommendation?: {
    count: number
    epochs: number | null
    level: 'trial' | 'avoid' | 'unknown'
    budget_mib: number | null
    reasons: string[]
    mock: boolean
  } | null
  sources: number
  included: number
  excluded: number
  runs: Run[]
}
export type Report = {
  version: string
  token: string
  checks: { level: 'error' | 'warning' | 'ok' | 'skipped'; key: string; message: string }[]
  output_dir: string
  included: number
  excluded: number
  sample_count: number
}
export const active = (run?: Run) => run?.status === 'running' || run?.status === 'stopping'
export const mode = (dry: boolean) => (dry ? '演练 · 不生成真实权重' : '真实训练')
export const states = {
  running: '运行中',
  stopping: '正在停止 · 等待进程退出',
  stopped: '已停止',
  completed: '已完成',
  failed: '失败',
  unverified: '产物待核对',
}
export const date = (value: string) => new Date(value).toLocaleString('zh-CN', { hour12: false })
export const version = (run: Run) =>
  /^[a-f0-9]{32}$/.test(run.run_id) ? run.run_id.slice(0, 10) : run.run_id
export const point = (run: Run) =>
  run.checkpoints.filter((c) => c.resumable).sort((a, b) => b.step - a.step)[0]

export function parse(fields: Field[], values: Params) {
  const params: Params = {},
    errors: Record<string, string> = {}
  for (const f of fields) {
    const k = f.key,
      v = values[k]
    if (f.type === 'number' || f.type === 'integer') {
      const n = Number(v)
      if (
        !/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(String(v).trim()) ||
        !Number.isFinite(n) ||
        (f.type === 'integer' && !Number.isSafeInteger(n))
      )
        errors[k] = f.type === 'integer' ? '请输入整数' : '请输入有效数字'
      else if ((f.min != null && n < f.min) || (f.max != null && n > f.max))
        errors[k] = '超出允许范围'
      else if (
        f.step &&
        Math.abs((n - (f.min ?? 0)) / f.step - Math.round((n - (f.min ?? 0)) / f.step)) > 1e-7
      )
        errors[k] = '请按间隔 ' + f.step + ' 输入'
      params[k] = n
    } else {
      if (f.type === 'select' && !f.options?.includes(String(v))) errors[k] = '请选择有效选项'
      params[k] = v
    }
  }
  return { params, errors }
}

export type PackageResult = Pick<
  Report,
  'version' | 'checks' | 'output_dir' | 'included' | 'excluded'
> & {
  preview?: Record<string, string | string[] | string[][]>
  exported?: boolean
  commands?: string[][]
}
