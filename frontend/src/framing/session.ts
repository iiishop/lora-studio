import { endpoint, request, Problem, type Project, type Item } from '../projects'
import { pixels, type Box, type Rect } from './geometry'
export type Selection = { crop_id: string; box: Box; ratio: string; res: number; from_id?: string }
export type Crop = Selection & {
  item_id: string
  effective_box: Box
  crop_version: string
  vision: number[]
  train: number[]
  excluded: boolean
  legacy_full: boolean
  has_results: boolean
}
export type Frame = {
  source_id: string
  source_version: string
  version: string
  width: number
  height: number
  crops: Crop[]
}
export type Receipt = { project: Project; frame: Frame }
export const sourcePath = (pid: string, id: string) =>
  endpoint(pid) + '/sources/' + encodeURIComponent(id)
export const ratios = ['原比例', '自动', '1:1', '3:4', '2:3', '9:16', '4:3', '3:2', '16:9']
export function editable({ crop_id, box, ratio, res }: Selection) {
  return { crop_id, box, ratio, res }
}
type Snapshot = { rows: Selection[]; active?: string }
type Failure = 'unknown' | 'conflict' | 'failed' | 'denied'
// The workbench retains one source until leave() drains. One PUT owns
// the project version at a time. Row-array identity distinguishes a new
// edit from a focus change while that write is in flight.
export class Session {
  past: Snapshot[] = []
  future: Snapshot[] = []
  current: Snapshot
  failure?: Failure
  dirty = false
  saving = false
  private timer?: ReturnType<typeof setTimeout>
  private next?: () => void
  private confirmed = new Set<string>()
  // History can outlive both a removed draft parent and its last server receipt.
  private parents = new Map<string, string | undefined>()
  private persisted = new Set<string>()
  private owners = new Map<string, Item>()
  private remember(frame: Frame, items: Item[]) {
    for (const crop of frame.crops) this.persisted.add(crop.crop_id)
    for (const item of items)
      if (item.source_id === frame.source_id && item.crop_id) this.owners.set(item.crop_id, item)
  }
  // Stop at a saved ID, or (for PUT) a parent being created in the same batch.
  // An unknown/cyclic reference must reach validation, never become an unbound copy.
  private origin(id: string | undefined, batch?: Set<string>) {
    const seen = new Set<string>()
    while (id !== undefined && !this.persisted.has(id) && !batch?.has(id) && this.parents.has(id)) {
      if (seen.has(id)) return id
      seen.add(id)
      id = this.parents.get(id)
    }
    return id
  }
  owner(row: Selection, items: Item[]) {
    const id = this.origin(row.crop_id)
    return id === undefined
      ? items[0]
      : (items.find((x) => x.crop_id === id) ?? this.owners.get(id))
  }
  constructor(
    public pid: string,
    public frame: Frame,
    active: string | undefined,
    private render: () => void,
    private accept: (p: Project) => void,
    items: Item[] = [],
  ) {
    this.remember(frame, items)
    this.current = {
      rows: frame.crops.map(editable),
      active: frame.crops.find((c) => c.crop_id === active)?.crop_id ?? frame.crops[0]?.crop_id,
    }
  }
  get leaving() {
    return !!this.next && !this.failure
  }
  // Translation preserves the server's inset, including pixel rounding and legacy focus.
  effective(row: Selection, outer: Rect): Rect | undefined {
    const crop = this.frame.crops.find((c) => c.crop_id === row.crop_id)
    if (!crop || crop.ratio !== row.ratio || crop.res !== row.res) return undefined
    const size = { w: this.frame.width, h: this.frame.height }
    const original = pixels(crop.box, size)
    if (original.w !== outer.w || original.h !== outer.h) return undefined
    const actual = pixels(crop.effective_box, size)
    return { ...actual, x: actual.x + outer.x - original.x, y: actual.y + outer.y - original.y }
  }
  select(active: string) {
    this.current = { ...this.current, active }
    this.render()
  }
  private allow(rows: Selection[]) {
    const removed = this.frame.crops.filter(
      (c) =>
        c.has_results &&
        !this.confirmed.has(c.crop_id) &&
        !rows.some((r) => r.crop_id === c.crop_id),
    )
    if (
      removed.length &&
      !window.confirm('删除选区将移除关联标注，撤销无法恢复标注。确认删除选区？')
    )
      return false
    removed.forEach((c) => this.confirmed.add(c.crop_id))
    return true
  }
  edit(rows: Selection[], active?: string, delay = false) {
    if (this.leaving || !this.allow(rows)) return
    for (const row of rows)
      if (!this.persisted.has(row.crop_id) && !this.parents.has(row.crop_id))
        this.parents.set(row.crop_id, row.from_id)
    if (!delay || !this.timer) this.past = [...this.past.slice(-49), this.current]
    this.future = []
    this.put({ rows, active }, delay)
  }
  undo(redo = false) {
    if (this.leaving) return
    const stack = redo ? this.future : this.past
    if (stack.length && !this.allow(stack.at(-1)!.rows)) return
    const target = stack.pop()
    if (!target) return
    const other = redo ? this.past : this.future
    other.push(this.current)
    this.put(target, false)
  }
  private put(s: Snapshot, delay: boolean) {
    this.current = s
    this.dirty = true
    clearTimeout(this.timer)
    this.timer = delay ? setTimeout(() => this.flush(), 250) : undefined
    this.render()
    if (!delay) this.flush()
  }
  leave(fn: () => void) {
    this.next = fn
    this.render()
    this.flush()
  }
  stay() {
    this.next = undefined
  }
  discard(frame: Frame, items: Item[] = []) {
    this.parents.clear()
    this.persisted.clear()
    this.owners.clear()
    this.remember(frame, items)
    this.frame = frame
    this.confirmed.clear()
    this.current = { rows: frame.crops.map(editable), active: frame.crops[0]?.crop_id }
    this.failure = undefined
    this.dirty = false
    this.past = []
    this.future = []
    this.flush()
  }
  flush() {
    clearTimeout(this.timer)
    this.timer = undefined
    if (this.saving || this.failure) return
    if (this.dirty) {
      void this.save()
      return
    }
    const fn = this.next
    this.next = undefined
    this.render()
    fn?.()
  }
  private async save() {
    if (!this.allow(this.current.rows)) {
      this.failure = 'failed'
      this.render()
      return
    }
    this.saving = true
    this.render()
    const { rows } = this.current
    const { version, source_id, source_version, crops: old } = this.frame
    const kept = (c: Crop) => rows.some((r) => r.crop_id === c.crop_id)
    const batch = new Set(rows.map((r) => r.crop_id))
    const crops = rows.map((r) => {
      const base = editable(r)
      if (this.persisted.has(r.crop_id)) return base
      const from_id = this.origin(this.parents.get(r.crop_id), batch)
      return from_id === undefined ? base : { ...base, from_id }
    })
    try {
      const receipt = await request<Receipt>(
        sourcePath(this.pid, source_id) + '/crops',
        {
          version,
          source_version,
          crops,
          legacy_action: old.some((c) => c.legacy_full)
            ? old.some((c) => c.legacy_full && kept(c))
              ? 'keep'
              : 'replace'
            : undefined,
          confirm_delete: old.some((c) => c.has_results && !kept(c)) || undefined,
        },
        'PUT',
      )
      const { project, frame } = receipt
      if (
        project.id !== this.pid ||
        frame.source_id !== source_id ||
        frame.source_version !== source_version ||
        project.version !== frame.version ||
        frame.crops.length !== rows.length ||
        rows.some((r, i) => {
          const saved = frame.crops[i]
          return (
            r.crop_id !== saved.crop_id ||
            r.ratio !== saved.ratio ||
            r.res !== saved.res ||
            r.box.some((value, index) => Math.abs(value - saved.box[index]) > 1e-9)
          )
        })
      )
        throw Error()
      this.frame = frame
      this.remember(frame, project.items ?? [])
      this.confirmed.clear()
      if (this.current.rows === rows) {
        this.dirty = false
        this.current = { ...this.current, rows: frame.crops.map(editable) }
      }
      this.accept(project)
    } catch (e) {
      this.failure = !(e instanceof Problem)
        ? 'unknown'
        : e.message === 'invalid_origin'
          ? 'denied'
          : /stale|not_found/.test(e.message)
            ? 'conflict'
            : 'failed'
    } finally {
      this.saving = false
      this.render()
      if (!this.timer && !this.failure) this.flush()
    }
  }
}
