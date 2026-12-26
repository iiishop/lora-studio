export type Entry = { id: string; name: string }
export type Profile = Entry & {
  fields?: import('./training/model').Field[]
  status?: string
  architecture?: string
  engine_ref?: { id?: string; version?: string }
  caption_advice?: string
  dependencies?: string[]
  exports?: string[]
  memory?: { vram_mib: number; tiers: Record<string, number> }
  dry_run_available?: boolean
  capabilities?: { export: boolean; dry_run: boolean; train: boolean }
  triggers?: string[]
  defaults?: Record<string, unknown>
}
export type Registry = { tasks: Profile[]; models: Profile[]; issues?: string[] }
export type Info = { name: string; trigger: string; task_type: string; base_model: string }
export type Item = {
  source_id: string
  crop_id: string | null
  legacy_full: boolean
  has_results: boolean
  id: string
  filename: string
  region: number[] | null
  source_group: string
  group_id: string | null
  group_word: string
  group: string
  word: string
  parts: string[]
  shared: boolean
  excluded: boolean
  prefix: string
}
export type Project = Entry &
  Info & {
    version: string
    directory: string
    defaults: Record<string, unknown>
    last_root: string
    items: Item[]
  }
export type Report = { project: Project; added: number; duplicates: number; warnings: string[] }
export function variant(task?: Profile) {
  return task?.triggers?.includes('skin') ? '皮肤' : task?.triggers?.includes('outfit') ? '套装' : ''
}
export function invalidWord(word: string) {
  return /[,，\r\n]/.test(word) || word.trim().toLowerCase() === '_base' || word.length > 256
}
export const wordHelp = '请使用单个词组，最多 256 个字符，不能包含逗号、换行或使用 _base'
export const absolute = (s: string) => /^(\/|[A-Za-z]:[\\/]|\\\\)/.test(s.trim())
export const endpoint = (id: string) => '/api/projects/' + encodeURIComponent(id)
export const messages: Record<string, string> = {
  absolute_directory_required: '请填写本机绝对路径。',
  invalid_origin: '写入来源无效，请从本机工作台入口重新打开。',
  project_exists: '这里已有项目，请打开已有项目或改选目录。',
  project_not_found: '找不到项目，请重新选择含 project.json 的目录。',
  empty_directory: '目录为空，请改选有图片的目录。',
  no_supported_images: '未找到支持的图片，请选择含 PNG、JPEG、WebP、BMP 或 TIFF 的目录。',
  directory_not_found: '目录不可读，请检查路径和权限后重试。',
  invalid_image_or_caption: '图片或同名标注无效，请检查文件后重试。',
  invalid_project: '项目不可读，请检查 project.json 并重新选择目录。',
  unknown_profile: '类型或模型未注册，请重新选择。',
  invalid_word: wordHelp,
  invalid: '请核对各字段和目录后重试。',
  project_unavailable: '项目暂时不可用，请检查目录和权限后重试。',
  offline: '无法读取，请检查本机服务后重试。',
}
export class Problem extends Error {}
export async function request<T>(
  path: string,
  body?: unknown,
  method = body ? 'POST' : 'GET',
): Promise<T> {
  const res = await fetch(path, {
    method,
    signal: AbortSignal.timeout(body ? 120000 : 10000),
    cache: 'no-store',
    ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
  })
  const data = await res.json()
  if (!res.ok) {
    if (res.status >= 500 && data.detail !== 'project_unavailable') throw Error()
    throw new Problem(typeof data.detail === 'string' ? data.detail : 'invalid')
  }
  return data
}

export type Change = {
  scope: 'items' | 'groups' | 'project'
  id: string
  field: keyof Info | 'shared' | 'excluded' | 'word'
  value: string | boolean
  label: string
}
export type Draft = Record<string, Change>
export const key = (scope: Change['scope'], id: string, field: string) => [scope, id, field].join('/')
export function current(p: Project, c: Change) {
  if (c.scope === 'project') return p[c.field as keyof Info]
  const row = p.items.find((x) => (c.scope === 'groups' ? x.group_id === c.id : x.id === c.id))
  return c.scope === 'groups' ? row?.group_word : row?.[c.field as 'word' | 'shared' | 'excluded']
}
export function revise(p: Project, draft: Draft, c: Change) {
  const next = { ...draft },
    k = key(c.scope, c.id, c.field)
  if (current(p, c) === c.value) delete next[k]
  else next[k] = c
  return next
}
export function patch(p: Project, draft: Draft) {
  const body: Record<string, unknown> = { version: p.version }
  type Row = { id: string } & Partial<Pick<Item, 'word' | 'excluded' | 'shared'>>
  const rows = { groups: new Map<string, Row>(), items: new Map<string, Row>() }
  for (const { scope, id, field, value } of Object.values(draft)) {
    if (scope === 'project') body[field] = value
    else rows[scope].set(id, { ...rows[scope].get(id), id, [field]: value })
  }
  for (const name of ['groups', 'items'] as const)
    if (rows[name].size) body[name] = Array.from(rows[name].values())
  return body
}
export function metadata(p: Project, d: Draft): Info {
  return {
    ...p,
    ...Object.fromEntries(
      Object.values(d)
        .filter((c) => c.scope === 'project')
        .map((c) => [c.field, c.value]),
    ),
  }
}
