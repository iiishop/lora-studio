import { endpoint, messages, Problem, type Project } from '../projects'
export type Slot = '短' | '中' | '长'
export type Endpoint = {
  backend: 'openai' | 'blip'
  base_url: string
  model: string
  timeout: number
  concurrency: number
}
export type Form = Endpoint & { key_action: 'keep' | 'replace' | 'clear'; api_key?: string }
export type Settings = {
  mode: Slot | '混合'
  label_line: boolean
  excluded: string[]
  groups: Record<string, { terms: string[]; notes: string; refs: string[] }>
}
export type Edit = { crop_id: string; crop_version: string; texts: Partial<Record<Slot, string>> }
export type Row = Edit & {
  item_id: string
  group: string
  prefix: string
  lines: string[]
  errors: Partial<Record<Slot, string>>
  review: string[]
  blocked: boolean
  vision: number[]
}
export type Message = { role: string; content: string }
export type Target = {
  crop_id: string
  crop_version: string
  group: string
  slot: Slot | 'terms'
  overwrite: boolean
  messages: Message[]
}
export type Entry = Omit<Target, 'messages'> & {
  status: 'queued' | 'running' | 'success' | 'failed' | 'cancelled' | 'stale' | 'unknown'
  error: string
}
export type Job = {
  id: string
  status: 'running' | 'stopping' | 'done' | 'cancelled' | 'interrupted'
  entries: Entry[]
}
export type State = {
  project: Project
  endpoint: (Endpoint & { has_key: boolean }) | null
  blip_available: boolean
  settings: Settings
  label_percent: number | null
  rows: Row[]
  skipped: Record<string, string>
  conflicts: { key: string; owners: { group: string; term: string }[] }[]
  candidates: {
    group: string
    term: string
    scope: 'shared' | 'character' | 'scene'
    sources: string[]
  }[]
  job: Job | null
  pending: Entry[]
}
export type Plan = { token: string; targets: Target[] }
export type Scope = 'all' | 'group' | 'crop' | 'terms' | 'retry' | 'resume'
export const slots: Slot[] = ['短', '中', '长']
export const required = (s: Settings) => (s.mode === '混合' ? slots : [s.mode])
export const complete = (r: Row, s: Settings) =>
  required(s).every((k) => r.texts[k]?.trim() && !r.errors[k])
export const active = (job: Job | null) => job?.status === 'running' || job?.status === 'stopping'
export const image = (p: Project, r: Pick<Edit, 'crop_id' | 'crop_version'>) =>
  endpoint(p.id) +
  '/crops/' +
  encodeURIComponent(r.crop_id) +
  '/image?target=vision&crop_version=' +
  encodeURIComponent(r.crop_version)
export function catalog(p: Project) {
  const items = new Map(p.items.map((x) => [x.id, x]))
  const groups = new Map(p.items.map((x) => [x.group_id, x.group || x.group_word]))
  const numbers = new Map<string, number>(),
    counts = new Map<string, number>()
  for (const x of p.items) {
    const n = (counts.get(x.source_id) ?? 0) + 1
    numbers.set(x.id, n)
    counts.set(x.source_id, n)
  }
  return {
    group: (id: string) => (id === 'shared' ? '公共' : groups.get(id) || '未命名组'),
    frame: (row: Row) => numbers.get(row.item_id),
    name: (row: Row) =>
      (items.get(row.item_id)?.filename ?? '选区') + ' · 框 ' + numbers.get(row.item_id),
  }
}
const reasons: Record<string, string> = {
  ...messages,
  invalid_input: '请核对输入内容',
  invalid_endpoint: '请核对地址、模型、超时和并发数',
  invalid_terms: '请核对重复词及共享、专属与排除项的归属',
  invalid_caption: '正文无效，请检查重复档位、前缀和分隔符',
  conflict: '请先解决目标组的专属词冲突',
  unavailable: '请检查本地资源或切换视觉 API',
  empty_plan: '没有符合条件的选区',
  auth: '鉴权失败，请重新设置密钥',
  model: '模型不可用，请核对模型名称',
  timeout: '请求超时，请增加时限或降低并发',
  connection: '连接失败，请核对地址和服务',
  invalid_response: '回复无效，请检查模型识图能力',
  stale_crop: '裁切已变更，请复核',
  stale_plan: '发送范围已变更，请重新核对',
  job_active: '已有任务正在运行',
  stale_version: '项目已在其他窗口更新',
  missing: '缺少正文',
  duplicate: '与其他档重复',
  invalid: '内容无效',
  excluded: '已排除',
  pending: '待确认裁切',
}
export function reason(e: unknown) {
  const code = e instanceof Problem ? e.message : typeof e === 'string' ? e : 'offline'
  return Object.hasOwn(reasons, code)
    ? reasons[code]
    : /^http_\d{3}$/.test(code)
      ? '服务返回 ' + code.slice(5)
      : '操作失败，请核对设置后重试'
}
export function destination(value: string) {
  try {
    const u = new URL(value)
    const local = ['localhost', '127.0.0.1', '[::1]'].includes(u.hostname)
    if (
      u.username ||
      u.password ||
      /[?#]/.test(value) ||
      !(u.protocol === 'https:' || (local && u.protocol === 'http:'))
    )
      return
    return { local, host: u.host }
  } catch {
    return
  }
}
export function summary(job: Job) {
  const states = new Map<string, Set<Entry['status']>>()
  for (const e of job.entries) {
    const set = states.get(e.crop_id) ?? new Set()
    set.add(e.status)
    states.set(e.crop_id, set)
  }
  const counts = { success: 0, failed: 0, cancelled: 0, remaining: 0, check: 0, total: states.size }
  for (const set of states.values()) {
    if (set.has('queued') || set.has('running')) counts.remaining++
    else if (set.has('failed')) counts.failed++
    else if (set.has('unknown') || set.has('stale')) counts.check++
    else if (set.has('cancelled')) counts.cancelled++
    else counts.success++
  }
  return counts
}

export function entries(state: State) {
  return [...(state.job?.entries ?? []), ...state.pending]
}

export function jobNotice(job: Job, pending: Entry[]) {
  const count = (status: Entry['status']) => job.entries.filter((e) => e.status === status).length
  const success = count('success'),
    failed = count('failed'),
    cancelled = count('cancelled')
  const check = job.entries.length - success - failed - cancelled
  const parts = [
    job.status === 'cancelled' ? '已停止' : job.status === 'interrupted' ? '任务已中断' : '',
    success > 0 && success + ' 档成功',
    failed > 0 && failed + ' 档失败',
    cancelled > 0 && cancelled + ' 档未执行',
    check > 0 && check + ' 档待核对',
    pending.length > 0 && '上批还有 ' + pending.length + ' 档待处理',
  ]
  return {
    message: parts.filter(Boolean).join(' · ') || '请查看任务明细',
    warning:
      job.status !== 'done' || !success || success !== job.entries.length || pending.length > 0,
  }
}
